"""One GPU seat. The API process starts and stops speech servers. It does not import torch."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from pasteit.errors import PasteItError
from pasteit.speech import SpeechError, get_json, post_speech
from pasteit.speech_engines import CHATTERBOX_PORT, KOKORO_PORT, VOX_PORT
from pasteit.tts_lane import (
    MIN_FREE_VRAM_BYTES,
    MIN_RAM_TO_LOAD,
    lane_path,
    mem_available_bytes,
    speak_deadline,
)

# Unload the resident model after ten quiet minutes so the desktop
# gets the GPU back. A queued or in-flight speak resets the timer.
IDLE_SECONDS = 10 * 60
# Long-load rule: model load waits up to 40 min (2400s).
# Legacy 30/60/120s caps are gone — a big first-time load (weights
# download, CUDA init, sm_120 compile) must not fail fast.
READY_TIMEOUT_SECONDS = 40 * 60
_REPO = Path(__file__).resolve().parents[1]
_SIBLING = _REPO.parent / "PasteItpc"

LABELS = {
    "kokoro": "Kokoro",
    "voxcpm2": "Vox",
    "chatterbox": "Chatterbox",
}


@dataclass(frozen=True)
class EngineSpec:
    """How to start one speech server. Each engine has its own venv and port.

    Kokoro borrows the OptimalX voice environment. Vox and Chatterbox
    keep their own, because their CUDA builds do not share a venv.
    """
    engine: str
    label: str
    port: int
    python: Path
    script: Path
    model: str
    voice: str
    ready_timeout: float = READY_TIMEOUT_SECONDS


def _find_python(candidates: list[Path]) -> Path:
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    # No venv python exists yet (e.g. .venv-voxcpm never built) — fall back
    # to the running interpreter instead of a dead path so the error
    # surfaces at load, not as 'Speech Python is missing'.
    return Path(sys.executable)


def engine_specs() -> dict[str, EngineSpec]:
    kokoro_py = _find_python([
        Path.home() / ".venvs" / "optimalx-voice" / "bin" / "python",
        _REPO / ".venv" / "bin" / "python",
        Path(sys.executable),
    ])
    vox_py = _find_python([
        _REPO / ".venv-voxcpm" / "bin" / "python",
        Path.home() / ".venvs" / "voxcpm" / "bin" / "python",
        _SIBLING / ".venv-voxcpm" / "bin" / "python",
    ])
    chatterbox_py = _find_python([
        _REPO / ".venv-chatterbox" / "bin" / "python",
        Path.home() / ".venvs" / "chatterbox" / "bin" / "python",
        _SIBLING / ".venv-chatterbox" / "bin" / "python",
    ])
    return {
        "kokoro": EngineSpec(
            "kokoro",
            "Kokoro",
            KOKORO_PORT,
            kokoro_py,
            _REPO / "tts" / "kokoro_openai_server.py",
            "hexgrad/Kokoro-82M",
            "af_bella",
            READY_TIMEOUT_SECONDS,
        ),
        "voxcpm2": EngineSpec(
            "voxcpm2",
            "Vox",
            VOX_PORT,
            vox_py,
            _REPO / "tts" / "voxcpm_openai_server.py",
            "openbmb/VoxCPM2",
            "clear_narrator",
            READY_TIMEOUT_SECONDS,
        ),
        "chatterbox": EngineSpec(
            "chatterbox",
            "Chatterbox",
            CHATTERBOX_PORT,
            chatterbox_py,
            _REPO / "tts" / "chatterbox_openai_server.py",
            "ResembleAI/chatterbox-turbo",
            "builtin",
            READY_TIMEOUT_SECONDS,
        ),
    }


def nvidia_free_vram() -> int:
    """Free VRAM in bytes, from nvidia-smi. No torch import."""
    try:
        completed = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    line = (completed.stdout or "").strip().splitlines()
    if not line:
        return 0
    try:
        return int(line[0].split()[0]) * 1024 * 1024
    except (IndexError, ValueError):
        return 0


class _Ticket:
    def __init__(self) -> None:
        self.event = threading.Event()
        self.cancelled = False
        self.active = False


def engine_log_path(engine: str) -> Path:
    """Per-engine speech-server log. Respects PASTEIT_TTS_LOCK dir in tests."""
    try:
        base = lane_path().parent
    except Exception:
        base = Path.home() / ".local" / "share" / "pasteit-studio"
    log_dir = base / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return log_dir / f"{engine}.log"


def _tail_log(path: Path, limit: int = 20) -> str:
    try:
        data = path.read_bytes()[-8192:]
        lines = data.decode("utf-8", "replace").splitlines()
        return "\n".join(lines[-limit:])
    except Exception:
        return ""


def _health_ready(url: str) -> bool:
    try:
        body = get_json(url, timeout=1)
    except Exception:
        return False
    return body.get("status") == "ready"


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


class Runner:
    def __init__(
        self,
        *,
        popen=subprocess.Popen,
        vram_free=nvidia_free_vram,
        ram_free=mem_available_bytes,
        post=post_speech,
        health=None,
        clock=time.monotonic,
        idle_seconds: float = IDLE_SECONDS,
        check_python: bool = True,
        on_change=None,
    ) -> None:
        self._popen = popen
        self._vram_free = vram_free
        self._ram_free = ram_free
        self._post = post
        self._health = health or _health_ready
        self._clock = clock
        self._idle_seconds = idle_seconds
        self._check_python = check_python
        self._on_change = on_change
        self._lock = threading.RLock()
        self._specs = engine_specs()
        self._proc: subprocess.Popen | None = None
        self._engine: str | None = None
        self._switching: str | None = None
        self._queue: list[_Ticket] = []
        self._busy = False
        self._last_used = clock()
        self._stop = threading.Event()
        self._idle = threading.Thread(target=self._idle_loop, name="pasteit-idle", daemon=True)
        self._idle.start()

    def status(self) -> dict:
        with self._lock:
            label = LABELS.get(self._engine) if self._engine else None
            return {
                "engine": self._engine,
                "model": label,
                "queue": len(self._queue),
                "switching": self._switching,
                "pid": None if self._proc is None else self._proc.pid,
            }

    def pill(self) -> dict:
        state = self.status()
        return {
            "model": state["model"],
            "queue": state["queue"],
            "switching": state["switching"],
        }

    def speak(
        self,
        engine: str,
        text: str,
        voice: str | None = None,
        speed: float = 1.0,
        extra: dict | None = None,
    ) -> bytes:
        """Speak one chunk on the named engine.

        Acquiring a ticket serializes jobs. Switching engines stops the
        resident process first, because the GPU seat holds one model.
        """
        spec = self._spec(engine)
        ticket = self._acquire()
        try:
            if ticket.cancelled:
                raise PasteItError("Speech cancelled")
            self._ensure(spec)
            if ticket.cancelled:
                raise PasteItError("Speech cancelled")
            self._touch()
            payload = {
                "model": spec.model,
                "input": text,
                "voice": voice or spec.voice,
                "speed": speed,
                "response_format": "wav",
            }
            if extra:
                payload.update(extra)
            try:
                # The socket stays quiet until the WAV is finished, so this
                # has to match the deadline inside the speech process.
                # Otherwise the studio gives up while the model is still
                # encoding a new voice.
                reference = str((extra or {}).get("reference_wav_path") or "")
                audio = self._post(
                    f"http://127.0.0.1:{spec.port}/v1/audio/speech",
                    payload,
                    timeout=speak_deadline(reference),
                )
            except SpeechError as exc:
                status = exc.status if 400 <= exc.status < 600 else 502
                raise PasteItError(str(exc), status=status) from exc
            self._touch()
            return audio
        finally:
            self._release(ticket)

    def cancel(self) -> dict:
        with self._lock:
            dropped = len(self._queue)
            for ticket in self._queue:
                ticket.cancelled = True
                ticket.event.set()
            self._queue.clear()
        self._notify()
        return {"cancelled": dropped}

    def shutdown(self) -> None:
        self._stop.set()
        self._stop_process()

    def unload_if_idle(self, now: float | None = None) -> bool:
        moment = self._clock() if now is None else now
        with self._lock:
            if self._busy or self._queue or self._proc is None:
                return False
            if moment - self._last_used < self._idle_seconds:
                return False
        self._stop_process()
        return True

    def _idle_loop(self) -> None:
        while not self._stop.wait(5):
            try:
                self.unload_if_idle()
            except Exception:
                continue

    def _spec(self, engine: str) -> EngineSpec:
        spec = self._specs.get(engine)
        if spec is None:
            raise PasteItError("Engine must be kokoro, voxcpm2, or chatterbox")
        return spec

    def _acquire(self) -> _Ticket:
        ticket = _Ticket()
        with self._lock:
            if not self._busy:
                self._busy = True
                ticket.active = True
                self._touch_locked()
                self._notify_locked()
                return ticket
            self._queue.append(ticket)
            self._notify_locked()
        ticket.event.wait()
        with self._lock:
            if ticket.cancelled:
                return ticket
            self._busy = True
            ticket.active = True
        return ticket

    def _release(self, ticket: _Ticket) -> None:
        if not ticket.active:
            return
        with self._lock:
            self._busy = False
            ticket.active = False
            self._touch_locked()
            if self._queue:
                self._queue.pop(0).event.set()
            self._notify_locked()

    def _ensure(self, spec: EngineSpec) -> None:
        """Start spec if it is not already the live process.

        The lock file in tts_lane is held by the child, not by us. A
        leftover holder is stopped before the new process is spawned.
        """
        with self._lock:
            if self._engine == spec.engine and self._proc is not None and self._proc.poll() is None:
                return
            self._switching = spec.label
            self._notify_locked()
        started = None
        try:
            self._stop_process()
            self._stop_lock_holder()
            self._recover_vram()
            self._refuse_if_tight()
            if self._check_python and not spec.python.is_file():
                raise PasteItError(f"Speech Python is missing: {spec.python}")
            log_path = engine_log_path(spec.engine)
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(log_path, "ab") as handle:
                    handle.write(
                        f"\n--- starting {spec.label} model={spec.model} port={spec.port} ---\n".encode()
                    )
            except Exception:
                pass
            log_file = None
            try:
                log_file = open(log_path, "ab")
            except Exception:
                log_file = None
            try:
                if log_file is None:
                    started = self._popen(
                        [str(spec.python), str(spec.script), "--host", "127.0.0.1", "--port", str(spec.port)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
                else:
                    started = self._popen(
                        [str(spec.python), str(spec.script), "--host", "127.0.0.1", "--port", str(spec.port)],
                        stdout=log_file,
                        stderr=subprocess.STDOUT,
                    )
            finally:
                try:
                    if log_file is not None:
                        log_file.close()
                except Exception:
                    pass
            self._wait_until_ready(spec, started)
            with self._lock:
                self._proc = started
                self._engine = spec.engine
                self._switching = None
                self._touch_locked()
                self._notify_locked()
        except Exception:
            with self._lock:
                self._switching = None
                if self._proc is not started:
                    self._notify_locked()
            if started is not None and self._proc is not started:
                _terminate(started)
            self._stop_process()
            raise

    def _refuse_if_tight(self) -> None:
        ram = self._ram_free()
        if ram and ram < MIN_RAM_TO_LOAD:
            raise PasteItError(
                f"Refusing to load a model with only {ram / 1024**3:.1f} GB of RAM free."
            )
        free = self._vram_free()
        if free < MIN_FREE_VRAM_BYTES:
            raise PasteItError(
                f"Refusing to load a model with only {free / 1024**3:.1f} GB of VRAM free."
            )

    def _recover_vram(self) -> None:
        deadline = self._clock() + 30
        while True:
            if self._vram_free() >= MIN_FREE_VRAM_BYTES:
                return
            if self._clock() >= deadline:
                break
            time.sleep(0.05)
        self._refuse_if_tight()

    def _wait_until_ready(self, spec: EngineSpec, proc: subprocess.Popen | None = None) -> None:
        timeout = float(getattr(spec, "ready_timeout", READY_TIMEOUT_SECONDS) or READY_TIMEOUT_SECONDS)
        deadline = self._clock() + timeout
        url = f"http://127.0.0.1:{spec.port}/health"
        while self._clock() < deadline:
            if proc is not None and proc.poll() is not None:
                tail = _tail_log(engine_log_path(spec.engine))
                hint = f" log={engine_log_path(spec.engine)}"
                msg = f"{spec.label} process exited unexpectedly (code {proc.poll()}).{hint}"
                if tail:
                    msg = f"{msg}\n{tail}"
                raise PasteItError(msg)
            try:
                probe = get_json(url, timeout=1)
                if probe.get("status") == "ready":
                    return
                if probe.get("status") == "error":
                    tail = _tail_log(engine_log_path(spec.engine))
                    hint = f" log={engine_log_path(spec.engine)}"
                    err = probe.get("error") or "engine failed to load"
                    msg = f"{spec.label} failed to load: {err}.{hint}"
                    if tail:
                        msg = f"{msg}\n{tail}"
                    raise PasteItError(msg)
            except Exception:
                pass
            if self._health(url):
                return
            time.sleep(0.05)
        tail = _tail_log(engine_log_path(spec.engine))
        hint = f" log={engine_log_path(spec.engine)}"
        if tail:
            raise PasteItError(
                f"{spec.label} did not become ready in {timeout:.0f}s.{hint}\n{tail}"
            )
        raise PasteItError(f"{spec.label} did not become ready in {timeout:.0f}s.{hint}")

    def _stop_process(self) -> None:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._engine = None
        if proc is None or proc.poll() is not None:
            return
        _terminate(proc)
        with self._lock:
            self._touch_locked()
            self._notify_locked()

    def _stop_lock_holder(self) -> None:
        """Stop whoever still holds the speech lock, then wait until that process is gone."""
        path = lane_path()
        if not path.is_file():
            return
        parts = path.read_text(encoding="utf-8").split()
        if len(parts) < 2 or parts[1] not in LABELS:
            return
        try:
            pid = int(parts[0])
        except ValueError:
            return
        if pid <= 1 or pid == os.getpid() or not _alive(pid):
            return
        os.kill(pid, signal.SIGTERM)
        deadline = self._clock() + 5
        while _alive(pid) and self._clock() < deadline:
            time.sleep(0.05)
        if _alive(pid):
            os.kill(pid, signal.SIGKILL)
            time.sleep(0.05)

    def _touch(self) -> None:
        with self._lock:
            self._touch_locked()

    def _touch_locked(self) -> None:
        self._last_used = self._clock()

    def _notify(self) -> None:
        with self._lock:
            self._notify_locked()

    def _notify_locked(self) -> None:
        if self._on_change is None:
            return
        try:
            self._on_change({"type": "speech", **self.pill()})
        except Exception:
            return
