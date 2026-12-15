"""Working takes for the cloning station. Save is the only step that touches a character.

A take lives in its own folder: source.wav, a meta JSON, and a preview
once pitch, pace, or space has been applied. Catalog takes speak one
fixed line so the clip is long enough to keep. Clone tests speak a
second line through the reference. Discard deletes the folder.
The character card is written only by save.
"""

from __future__ import annotations

import json
import re
import shutil
import threading
import uuid
from pathlib import Path

from pasteit.errors import PasteItError
from pasteit.fx import check_length, cut_edge_silence, decode_wav, probe_duration, render_region
from pasteit.speech_engines import ENGINE_CHATTERBOX, ENGINE_VOXXCPM2
from pasteit.store import Store

# Same passage the cloning station asks you to read. About twelve seconds,
# one speaker, enough different sounds for a clone to lock onto the voice.
CATALOG_LINE = (
    "The yellow lamp lit the quiet room. I set a fresh glass of water on the table, "
    "opened the window, and listened. The road ahead is bright, and the sky is clear."
)
CLONE_LINE = "Hello, I am your new character voice."
CLONE_ENGINES = {ENGINE_CHATTERBOX, ENGINE_VOXXCPM2}
CLONE_VOICE = {ENGINE_CHATTERBOX: "clone", ENGINE_VOXXCPM2: "custom"}


class TakeBook:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / "takes"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._jobs: dict[str, dict] = {}

    def from_file(self, store: Store | None, project_id: str | None, character: str | None, path: Path) -> dict:
        self._card(store, project_id, character)
        source = Path(path)
        if not source.is_file():
            raise PasteItError("That take file is missing", 404)
        take_id = _new_id()
        folder = self.dir / take_id
        folder.mkdir(parents=True)
        decode_wav(source, folder / "source.wav")
        duration = probe_duration(folder / "source.wav")
        meta = _fresh(take_id, project_id or "library", character or "voice", duration)
        self._write(folder, meta)
        return self.describe(take_id)

    def from_catalog(
        self,
        store: Store | None,
        project_id: str | None,
        character: str | None,
        engine: str,
        voice_id: str,
        speak,
        text: str | None = None,
    ) -> dict:
        """Speak the catalog line into a take. `speak` is the only place a model can load."""
        self._card(store, project_id, character)
        line = (text or "").strip() or CATALOG_LINE
        audio = speak(engine, line, voice_id or "")
        if not audio:
            raise PasteItError("The catalog voice returned no audio")
        take_id = _new_id()
        folder = self.dir / take_id
        folder.mkdir(parents=True)
        raw = folder / "incoming"
        raw.write_bytes(audio)
        try:
            decode_wav(raw, folder / "source.wav")
        finally:
            raw.unlink(missing_ok=True)
        duration = probe_duration(folder / "source.wav")
        meta = _fresh(take_id, project_id or "library", character or "voice", duration)
        meta["source_engine"] = engine
        self._write(folder, meta)
        return self.describe(take_id)

    def begin_catalog(
        self,
        store,
        project_id,
        character,
        engine,
        voice_id,
        speak,
        publish=None,
        text: str | None = None,
    ) -> dict:
        job_id = uuid.uuid4().hex
        self._jobs[job_id] = {"job_id": job_id, "status": "running", "type": "catalog", "engine": engine}

        def run() -> None:
            try:
                take = self.from_catalog(store, project_id, character, engine, voice_id, speak, text=text)
                self._jobs[job_id] = {"job_id": job_id, "status": "ready", "take": take, "take_id": take["id"]}
                _emit(publish, {"type": "take", "job_id": job_id, "status": "ready", "take": take})
            except PasteItError as exc:
                self._jobs[job_id] = {"job_id": job_id, "status": "error", "detail": str(exc)}
                _emit(publish, {"type": "take", "job_id": job_id, "status": "error", "detail": str(exc)})

        threading.Thread(target=run, name="pasteit-catalog-take", daemon=True).start()
        return {"job_id": job_id}

    def trim(self, take_id: str, start: float | None = None, end: float | None = None, silence: bool = False) -> dict:
        with self._lock:
            folder, meta = self._open(take_id)
            if silence:
                cut = folder / "cut.wav"
                cut_edge_silence(folder / "source.wav", cut)
                duration = probe_duration(cut)
                check_length(duration)
                cut.replace(folder / "source.wav")
                meta["start"] = 0.0
                meta["end"] = duration
            else:
                duration = probe_duration(folder / "source.wav")
                meta["start"] = max(0.0, float(start if start is not None else meta["start"]))
                meta["end"] = min(duration, float(end if end is not None else meta["end"]))
                if meta["end"] <= meta["start"]:
                    raise PasteItError("The trim needs a region")
                check_length(meta["end"] - meta["start"])
            self._forget_test(meta)
            self._write(folder, meta)
            return self._describe(folder, meta)

    def set_pitch(self, take_id: str, semitones: float) -> dict:
        return self._set(take_id, "pitch", _clamp(semitones, -6, 6, "Pitch stays between -6 and +6"))

    def set_pace(self, take_id: str, pace: float) -> dict:
        return self._set(take_id, "pace", _clamp(pace, 0.8, 1.3, "Pace stays between 0.8 and 1.3"))

    def set_space(self, take_id: str, preset: str) -> dict:
        from pasteit.fx import SPACES

        name = (preset or "").strip().casefold()
        if name not in SPACES:
            raise PasteItError("Unknown space preset")
        return self._set(take_id, "space", name)

    def set_bass(self, take_id: str, bass: float) -> dict:
        return self._set(take_id, "bass", _clamp(bass, -10, 10, "Bass stays between -10 and +10 dB"))

    def set_treble(self, take_id: str, treble: float) -> dict:
        return self._set(take_id, "treble", _clamp(treble, -10, 10, "Treble stays between -10 and +10 dB"))

    def set_quiver(self, take_id: str, quiver: float) -> dict:
        return self._set(take_id, "quiver", _clamp(quiver, 0.0, 1.0, "Quiver stays between 0.0 and 1.0"))

    def set_formant(self, take_id: str, formant: bool) -> dict:
        return self._set(take_id, "formant", bool(formant))

    def preview(self, take_id: str) -> dict:
        """Filtered take only. This does not call `speak`."""
        with self._lock:
            folder, meta = self._open(take_id)
            check_length(meta["end"] - meta["start"])
            self._render(folder, meta)
            return self._describe(folder, meta)

    def clone_test(self, take_id: str, engine: str, speak, text: str | None = None) -> dict:
        engine = (engine or "").strip()
        if engine not in CLONE_ENGINES:
            raise PasteItError("The clone test is Chatterbox or Vox")
        with self._lock:
            folder, meta = self._open(take_id)
            check_length(meta["end"] - meta["start"])
            preview = self._render(folder, meta)
            stamp = _stamp(folder, meta)
            reference = str(preview)
        line = (text or "").strip() or CLONE_LINE
        audio = speak(engine, line, CLONE_VOICE[engine], reference)
        if not audio:
            raise PasteItError("The clone test returned no audio")
        with self._lock:
            folder, meta = self._open(take_id)
            if _stamp(folder, meta) != stamp:
                raise PasteItError("The take changed before the clone test finished")
            (folder / "clone.wav").write_bytes(audio)
            meta["tested_engine"] = engine
            meta["tested_for"] = stamp
            self._write(folder, meta)
            return self._describe(folder, meta)

    def begin_clone(self, take_id: str, engine: str, speak, publish=None, text: str | None = None) -> dict:
        job_id = uuid.uuid4().hex
        self._jobs[job_id] = {"job_id": job_id, "status": "running", "type": "clone", "engine": engine, "take_id": take_id}

        def run() -> None:
            try:
                take = self.clone_test(take_id, engine, speak, text=text)
                self._jobs[job_id] = {"job_id": job_id, "status": "tested", "take": take, "take_id": take["id"]}
                _emit(publish, {"type": "take", "job_id": job_id, "status": "tested", "take": take})
            except PasteItError as exc:
                self._jobs[job_id] = {"job_id": job_id, "status": "error", "detail": str(exc)}
                _emit(publish, {"type": "take", "job_id": job_id, "status": "error", "detail": str(exc)})

        threading.Thread(target=run, name="pasteit-clone-test", daemon=True).start()
        return {"job_id": job_id}

    def save(self, store: Store | None, take_id: str, name: str | None = None) -> dict:
        with self._lock:
            folder, meta = self._open(take_id)
            if meta.get("tested_engine") not in CLONE_ENGINES or meta.get("tested_for") != _stamp(folder, meta):
                raise PasteItError("Save stays off until the clone test has played")
            clone_src = folder / "clone.wav"
            if not clone_src.is_file():
                raise PasteItError("Run the clone test before saving")
            proj = meta.get("project_id") or "library"
            char_name = (name or meta.get("character") or "voice").strip()
            dest = clone_path(self.root, proj, char_name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            temporary = dest.with_suffix(".tmp")
            shutil.copyfile(clone_src, temporary)
            temporary.replace(dest)
            engine = meta["tested_engine"]
            card = None
            if store and proj != "library":
                try:
                    card = store.assign_voice(
                        proj,
                        char_name,
                        CLONE_VOICE[engine],
                        engine=engine,
                        reference_wav_path=str(dest),
                    )
                except PasteItError:
                    pass
        return {"take_id": take_id, "path": str(dest), "character": card, "name": char_name, "engine": engine}

    def get_job(self, job_id: str) -> dict:
        return self._jobs.get(job_id) or {"job_id": job_id, "status": "unknown"}

    def list_clones(self) -> list[dict]:
        clones_dir = self.root / "voices" / "clones"
        if not clones_dir.is_dir():
            return []
        items = []
        for wav in sorted(clones_dir.glob("*/*.wav"), key=lambda p: p.stat().st_mtime, reverse=True):
            proj = wav.parent.name
            name = wav.stem
            stat = wav.stat()
            duration = probe_duration(wav) if stat.st_size > 44 else 0.0
            items.append({
                "name": name,
                "project_id": proj,
                "path": str(wav),
                "size_bytes": stat.st_size,
                "mtime": stat.st_mtime,
                "duration": duration,
                "url": f"/api/clones/{proj}/{wav.name}",
            })
        return items

    def delete_clone(self, name: str, project_id: str = "library") -> dict:
        slug = re.sub(r"[^a-z0-9]+", "-", (name or "").casefold()).strip("-") or "voice"
        clones_dir = self.root / "voices" / "clones"
        target = clones_dir / project_id / f"{slug}.wav"
        if target.is_file():
            target.unlink()
            return {"deleted": True, "name": name, "project_id": project_id}
        target2 = clones_dir / project_id / f"{name}.wav"
        if target2.is_file():
            target2.unlink()
            return {"deleted": True, "name": name, "project_id": project_id}
        for candidate in clones_dir.glob(f"*/*{slug}*.wav"):
            candidate.unlink()
            return {"deleted": True, "name": name, "project_id": candidate.parent.name}
        raise PasteItError("Cloned voice file not found", 404)

    def discard(self, take_id: str) -> dict:
        with self._lock:
            folder, _meta = self._open(take_id)
            shutil.rmtree(folder)
        return {"take_id": take_id, "discarded": True}

    def audio_file(self, take_id: str, kind: str) -> Path:
        folder, _meta = self._open(take_id)
        name = {"source": "source.wav", "preview": "preview.wav", "clone": "clone.wav"}.get(kind)
        if name is None:
            raise PasteItError("Unknown take audio", 404)
        path = (folder / name).resolve()
        if folder.resolve() not in path.parents or not path.is_file():
            raise PasteItError("That take audio is not ready", 404)
        return path

    def describe(self, take_id: str) -> dict:
        with self._lock:
            folder, meta = self._open(take_id)
            return self._describe(folder, meta)

    def _set(self, take_id: str, field: str, value) -> dict:
        with self._lock:
            folder, meta = self._open(take_id)
            if meta.get(field) != value:
                meta[field] = value
                self._forget_test(meta)
                self._write(folder, meta)
            return self._describe(folder, meta)

    def _render(self, folder: Path, meta: dict) -> Path:
        dest = folder / "preview.wav"
        render_region(
            folder / "source.wav",
            dest,
            float(meta["start"]),
            float(meta["end"]),
            float(meta["pitch"]),
            float(meta["pace"]),
            str(meta["space"]),
            bass=float(meta.get("bass", 0.0)),
            treble=float(meta.get("treble", 0.0)),
            quiver=float(meta.get("quiver", 0.0)),
            formant=bool(meta.get("formant", True)),
        )
        return dest

    def _open(self, take_id: str) -> tuple[Path, dict]:
        if not re.fullmatch(r"[0-9a-f]{16}", take_id or ""):
            raise PasteItError("Unknown take", 404)
        folder = self.dir / take_id
        meta_path = folder / "meta.json"
        if not meta_path.is_file():
            raise PasteItError("Unknown take", 404)
        return folder, json.loads(meta_path.read_text(encoding="utf-8"))

    def _write(self, folder: Path, meta: dict) -> None:
        path = folder / "meta.json"
        temporary = folder / "meta.json.tmp"
        temporary.write_text(json.dumps(meta), encoding="utf-8")
        temporary.replace(path)

    def _describe(self, folder: Path, meta: dict) -> dict:
        preview = folder / "preview.wav"
        stamp = int(preview.stat().st_mtime_ns // 1_000_000) if preview.is_file() else 0
        clone_file = folder / "clone.wav"
        clone_stamp = int(clone_file.stat().st_mtime_ns // 1_000_000) if clone_file.is_file() else 0
        take_id = meta["id"]
        return {
            "id": take_id,
            "project_id": meta["project_id"],
            "character": meta["character"],
            "start": meta["start"],
            "end": meta["end"],
            "pitch": meta["pitch"],
            "pace": meta["pace"],
            "space": meta["space"],
            "bass": float(meta.get("bass", 0.0)),
            "treble": float(meta.get("treble", 0.0)),
            "quiver": float(meta.get("quiver", 0.0)),
            "formant": bool(meta.get("formant", True)),
            "tested_engine": meta.get("tested_engine") or "",
            "can_save": bool(
                meta.get("tested_engine") in CLONE_ENGINES and meta.get("tested_for") == _stamp(folder, meta)
            ),
            "preview_mtime": stamp,
            "source_url": f"/api/takes/{take_id}/audio/source",
            "preview_url": f"/api/takes/{take_id}/audio/preview?v={stamp}",
            "clone_url": f"/api/takes/{take_id}/audio/clone?v={clone_stamp}",
        }

    @staticmethod
    def _card(store: Store | None, project_id: str | None, character: str | None) -> dict | None:
        if not store or not project_id:
            return None
        key = (character or "").strip().casefold()
        if not key:
            return None
        try:
            for card in store.characters(project_id):
                if card.get("name_key") == key or card.get("name", "").casefold() == key:
                    return card
        except Exception:
            pass
        return None

    @staticmethod
    def _forget_test(meta: dict) -> None:
        meta["tested_engine"] = ""
        meta["tested_for"] = ""


def clone_path(root: Path, project_id: str, character: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", (character or "").casefold()).strip("-") or "voice"
    return root / "voices" / "clones" / project_id / f"{slug}.wav"


def _fresh(take_id: str, project_id: str, character: str, duration: float) -> dict:
    return {
        "id": take_id,
        "project_id": project_id,
        "character": character.strip(),
        "start": 0.0,
        "end": duration,
        "pitch": 0.0,
        "pace": 1.0,
        "space": "dry",
        "bass": 0.0,
        "treble": 0.0,
        "quiver": 0.0,
        "formant": True,
        "tested_engine": "",
        "tested_for": "",
    }


def _stamp(folder: Path, meta: dict) -> str:
    source = folder / "source.wav"
    mtime = source.stat().st_mtime_ns if source.is_file() else 0
    return (
        f"{meta['start']:.3f}:{meta['end']:.3f}:{meta['pitch']}:{meta['pace']}:"
        f"{meta['space']}:{meta.get('bass', 0.0)}:{meta.get('treble', 0.0)}:"
        f"{meta.get('quiver', 0.0)}:{meta.get('formant', True)}:{mtime}"
    )


def _clamp(value: float, low: float, high: float, message: str) -> float:
    number = float(value)
    if number < low or number > high:
        raise PasteItError(message)
    return number


def _new_id() -> str:
    return uuid.uuid4().hex[:16]


def _emit(publish, payload: dict) -> None:
    if publish:
        publish(payload)
