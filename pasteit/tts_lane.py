"""One local speech model at a time.

A second model waits until the first process exits, and speech requests on
the live model wait in order. GPU runs also leave memory for the desktop
and stop instead of pushing the machine into a lockup.
"""

from __future__ import annotations

import fcntl
import logging
import os
import threading
import time
from pathlib import Path

log = logging.getLogger("pasteit.tts")

# This card drives the desktop too. Keep PyTorch inside 70% of VRAM.
GPU_MEMORY_FRACTION = 0.70
MIN_FREE_VRAM_BYTES = int(1.5 * 1024**3)
MIN_RAM_TO_LOAD = int(6 * 1024**3)
MIN_RAM_TO_SPEAK = int(3 * 1024**3)
# A catalog line finishes in seconds. Past three minutes the call is
# stuck, and a CUDA kernel cannot be cancelled, so the process exits
# and the GPU seat comes back. Encoding a new reference clip is a real
# job that runs past that, so a clone gets a longer backstop.
# Long-run rule: 40 min (2400s) for any speak / reference encode.
# Legacy 400s / 600s caps are gone — a slow CPU fallback or a big
# first-time model load must not fail fast.
SPEAK_DEADLINE_SECONDS = 40 * 60
REFERENCE_DEADLINE_SECONDS = 40 * 60
GPU_BREATHER_SECONDS = 0.4

_lane_file = None


class Overloaded(RuntimeError):
    """The machine does not have room for this speech job."""


class SpeechTurn:
    """Run speech jobs one at a time, in the order they arrived."""

    def __init__(self, logger: logging.Logger | None = None):
        self._log = logger or log
        self._mutex = threading.Lock()
        self._busy = False
        self._queue: list[threading.Event] = []

    @property
    def waiting(self) -> int:
        with self._mutex:
            return len(self._queue)

    def run(self, fn):
        event = threading.Event()
        with self._mutex:
            if self._busy:
                self._queue.append(event)
                ahead = len(self._queue)
                self._log.info("Queued. %s speech job(s) ahead.", ahead)
                start_now = False
            else:
                self._busy = True
                start_now = True
        if not start_now:
            event.wait()
        try:
            return fn()
        finally:
            with self._mutex:
                if self._queue:
                    self._queue.pop(0).set()
                else:
                    self._busy = False


def lane_path() -> Path:
    override = os.environ.get("PASTEIT_TTS_LOCK", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".local" / "share" / "pasteit-studio" / "tts.lane.lock"


def claim_tts(name: str) -> None:
    """Block until this process is the only speech model, then hold that seat.

    The seat is released when the process exits, including a kill.
    """
    global _lane_file
    if _lane_file is not None:
        return
    path = lane_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    announced = False
    while True:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if not announced:
                holder = _lane_holder(handle)
                log.info(
                    "Another speech model is loaded%s. Waiting for it to exit before loading %s.",
                    f" ({holder})" if holder else "",
                    name,
                )
                announced = True
            time.sleep(0.5)
    handle.seek(0)
    handle.truncate()
    handle.write(f"{os.getpid()} {name}\n")
    handle.flush()
    _lane_file = handle
    log.info("Only speech model loaded: %s", name)


def mem_available_bytes() -> int:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024
    except (OSError, IndexError, ValueError):
        return 0
    return 0


def assert_host_ram(minimum: int) -> None:
    available = mem_available_bytes()
    if available and available < minimum:
        raise Overloaded(
            f"Refusing to run speech with only {available / 1024**3:.1f} GB of RAM free."
        )


def install_cuda_guard(torch_module) -> None:
    """Cap this process so the desktop still has GPU memory."""
    torch_module.cuda.set_per_process_memory_fraction(GPU_MEMORY_FRACTION)
    torch_module.set_num_threads(4)


def assert_vram(torch_module) -> None:
    free, total = torch_module.cuda.mem_get_info()
    if free < MIN_FREE_VRAM_BYTES:
        torch_module.cuda.empty_cache()
        free, total = torch_module.cuda.mem_get_info()
    if free < MIN_FREE_VRAM_BYTES:
        raise Overloaded(
            f"Refusing to speak with only {free / 1024**3:.1f} GB of VRAM free "
            f"of {total / 1024**3:.1f} GB."
        )


def release_cuda() -> None:
    try:
        import torch
    except Exception:
        return
    if not torch.cuda.is_available():
        return
    try:
        torch.cuda.synchronize()
        torch.cuda.empty_cache()
    except Exception:
        log.exception("Could not return GPU memory")


def call_with_deadline(seconds: float, fn, on_timeout) -> object:
    """Run fn and call on_timeout if it is still going after seconds.

    The watcher cannot interrupt CUDA. on_timeout is exit_if_stuck,
    which leaves the process so the GPU seat is released.
    """
    done = threading.Event()

    def watch() -> None:
        if not done.wait(seconds):
            on_timeout()

    threading.Thread(target=watch, name="tts-deadline", daemon=True).start()
    try:
        return fn()
    finally:
        done.set()


def speak_deadline(reference: str) -> float:
    """How long this speech call may run before the process is killed.

    A catalog voice has no reference clip. A clone does, and the first
    pass has to encode that clip before it can speak.
    """
    return REFERENCE_DEADLINE_SECONDS if reference else SPEAK_DEADLINE_SECONDS


def exit_if_stuck(seconds: float | None = None) -> None:
    limit = SPEAK_DEADLINE_SECONDS if seconds is None else seconds
    log.error(
        "Speech ran longer than %s seconds. Exiting so it cannot keep the machine.",
        limit,
    )
    os._exit(75)


def release_tts() -> None:
    """Drop the speech-model seat. The process also drops it on exit."""
    global _lane_file
    handle = _lane_file
    _lane_file = None
    if handle is None:
        return
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass
    try:
        handle.close()
    except OSError:
        pass


def _lane_holder(handle) -> str:
    try:
        handle.seek(0)
        return handle.read().strip()
    except OSError:
        return ""
    finally:
        try:
            handle.seek(0)
        except OSError:
            pass
