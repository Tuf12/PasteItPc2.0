"""Chapter assembly, the ambient bed, and MP3 / M4B export. None of this speaks."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path

from pasteit.cache import AudioCache
from pasteit.errors import PasteItError
from pasteit.fx import probe_duration
from pasteit.store import Store

# Peak limiter at about -1.5 dBFS, matching the take filter in fx.py.
_LIMIT = 10 ** (-1.5 / 20)


class ExportBook:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.dir = root / "exports"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def start(
        self,
        store: Store,
        project_id: str,
        scope: str,
        fmt: str,
        *,
        scene_id: str | None = None,
        chapter_id: str | None = None,
        include_bed: bool = False,
        publish=None,
    ) -> dict:
        job_id = uuid.uuid4().hex
        with self._lock:
            self._jobs[job_id] = {"status": "running", "url": "", "detail": ""}

        def run() -> None:
            try:
                path = run_export(
                    store,
                    self.root,
                    project_id,
                    scope,
                    fmt,
                    scene_id=scene_id,
                    chapter_id=chapter_id,
                    include_bed=include_bed,
                    dest=self.dir / f"{job_id}.{_extension(fmt)}",
                )
                url = f"/api/exports/{job_id}/file"
                with self._lock:
                    self._jobs[job_id] = {"status": "done", "url": url, "detail": "", "path": str(path)}
                _emit(publish, {"type": "export", "job_id": job_id, "status": "done", "url": url})
            except PasteItError as exc:
                with self._lock:
                    self._jobs[job_id] = {"status": "error", "url": "", "detail": str(exc)}
                _emit(publish, {"type": "export", "job_id": job_id, "status": "error", "detail": str(exc)})

        threading.Thread(target=run, name="pasteit-export", daemon=True).start()
        return {"job_id": job_id}

    def status(self, job_id: str) -> dict:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise PasteItError("Unknown export", 404)
        return {"job_id": job_id, "status": job["status"], "url": job.get("url") or "", "detail": job.get("detail") or ""}

    def file(self, job_id: str) -> Path:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job or job.get("status") != "done":
            raise PasteItError("That export is not ready", 404)
        path = Path(job["path"])
        if not path.is_file():
            raise PasteItError("That export is not ready", 404)
        return path


def run_export(
    store: Store,
    root: Path,
    project_id: str,
    scope: str,
    fmt: str,
    *,
    scene_id: str | None = None,
    chapter_id: str | None = None,
    include_bed: bool = False,
    dest: Path | None = None,
) -> Path:
    """Write one file from renders already on disk. This does not call a speech engine."""
    project = store.project(project_id)
    kind = (fmt or "").strip().lower()
    if kind not in {"mp3", "m4b"}:
        raise PasteItError("Export format is MP3 or M4B")
    folder = root / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="pasteit-export-", dir=str(folder)))
    try:
        pieces, chapters, stereo = _program(
            store,
            project_id,
            scope,
            scene_id=scene_id,
            chapter_id=chapter_id,
            include_bed=include_bed,
            work=work,
        )
        program = work / "program.wav"
        _concat(pieces, program, 2 if stereo else 1)
        if dest is None:
            dest = root / "exports" / f"{uuid.uuid4().hex}.{kind}"
        dest.parent.mkdir(parents=True, exist_ok=True)
        title, artist, album = _tags(project, scope, chapters, scene_id, store)
        if kind == "mp3":
            _encode_mp3(program, dest, title, artist, album)
        else:
            _encode_m4b(program, dest, project, chapters, stereo, root)
        return dest
    finally:
        shutil.rmtree(work, ignore_errors=True)


def assemble(
    store: Store,
    root: Path,
    project_id: str,
    scope: str,
    *,
    chapter_id: str | None = None,
) -> dict:
    """Concatenate rendered scenes for the dock. The bed stays in the browser."""
    pieces, chapters, _stereo = _program(
        store,
        project_id,
        scope,
        chapter_id=chapter_id,
        include_bed=False,
    )
    folder = root / "playback" / project_id
    folder.mkdir(parents=True, exist_ok=True)
    name = "book.wav" if scope == "project" else f"{chapter_id}.wav"
    dest = folder / name
    _concat(pieces, dest, 1)
    ordered = [chapter["id"] for chapter in chapters]
    current = chapter_id if scope == "chapter" else None
    index = ordered.index(current) if current in ordered else -1
    return {
        "kind": scope,
        "url": f"/api/playback/{project_id}/{name}?v={int(dest.stat().st_mtime)}",
        "path": str(dest),
        "chapter_id": current,
        "previous_chapter_id": ordered[index - 1] if index > 0 else None,
        "next_chapter_id": ordered[index + 1] if index >= 0 and index + 1 < len(ordered) else None,
        "chapters": [{"id": chapter["id"], "title": chapter["title"], "start": chapter["start"]} for chapter in chapters],
    }


def chapter_starts(store: Store, project_id: str) -> list[float]:
    _pieces, chapters, _stereo = _program(store, project_id, "project", include_bed=False)
    return [chapter["start"] for chapter in chapters]


def delete_unused_lines(store: Store, cache: AudioCache, project_id: str) -> dict:
    """Drop line audio no current scene still needs. Previews stay."""
    store.project(project_id)
    used = _used_keys(store, cache)
    removed = 0
    for path in cache.cache_dir.rglob("*.wav"):
        if path.stem in used:
            continue
        path.unlink(missing_ok=True)
        removed += 1
    return {"project_id": project_id, "removed": removed}


def clear_project_lines(store: Store, cache: AudioCache, project_id: str) -> dict:
    """Delete this project's current line audio so the next render speaks it again."""
    store.project(project_id)
    removed = 0
    for key in _project_keys(store, project_id, cache):
        if cache.remove(key):
            removed += 1
    return {"project_id": project_id, "removed": removed}


def _program(
    store: Store,
    project_id: str,
    scope: str,
    *,
    scene_id: str | None = None,
    chapter_id: str | None = None,
    include_bed: bool = False,
    work: Path | None = None,
) -> tuple[list[Path], list[dict], bool]:
    tree = store.list_tree(project_id)
    chosen = _select(tree, scope, scene_id, chapter_id)
    pieces: list[Path] = []
    chapters: list[dict] = []
    cursor = 0.0
    stereo = False
    for chapter in chosen:
        start = cursor
        for scene_id_value in chapter["scene_ids"]:
            scene = store.get_scene(scene_id_value)
            speech = Path(scene.get("rendered_audio_path") or "")
            if not speech.is_file():
                raise PasteItError(f"Render {scene['title']} before exporting")
            duration = probe_duration(speech)
            bed = Path(scene.get("ambient_bed_path") or "")
            if include_bed and bed.is_file():
                if _channels(bed) > 1:
                    stereo = True
                if work is None:
                    raise PasteItError("The bed mix needs a work folder")
                mixed = work / f"bed-{scene['id']}.wav"
                mix_bed(
                    speech,
                    bed,
                    mixed,
                    float(scene.get("duck_db") if scene.get("duck_db") is not None else 6),
                    int(scene.get("duck_release_ms") or 200),
                    stereo=_channels(bed) > 1,
                )
                pieces.append(mixed)
            else:
                pieces.append(speech)
            cursor += duration
        chapters.append({"id": chapter["id"], "title": chapter["title"], "start": start, "end": cursor})
    if not pieces:
        raise PasteItError("Nothing to export")
    return pieces, chapters, stereo


def mix_bed(speech: Path, bed: Path, dest: Path, duck_db: float, release_ms: int, *, stereo: bool) -> None:
    """Duck the bed under speech with sidechaincompress, then limit the sum."""
    duration = probe_duration(speech)
    layout = "stereo" if stereo else "mono"
    ratio = max(1.0, 10 ** (float(duck_db) / 20.0))
    release = max(1, int(release_ms))
    graph = (
        f"[0:a]aformat=sample_fmts=s16:sample_rates=48000:channel_layouts={layout},asplit=2[dry][sc];"
        f"[1:a]aformat=sample_fmts=s16:sample_rates=48000:channel_layouts={layout},"
        f"atrim=0:{duration:.3f},asetpts=PTS-STARTPTS[bed];"
        f"[bed][sc]sidechaincompress=threshold=0.02:ratio={ratio:.4f}:attack=20:release={release}:makeup=1[ducked];"
        f"[dry][ducked]amix=inputs=2:duration=first:normalize=0,alimiter=limit={_LIMIT:.6f}[out]"
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    _ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(speech),
            "-stream_loop",
            "-1",
            "-i",
            str(bed),
            "-filter_complex",
            graph,
            "-map",
            "[out]",
            "-t",
            f"{duration:.3f}",
            str(dest),
        ]
    )


def _select(tree: dict, scope: str, scene_id: str | None, chapter_id: str | None) -> list[dict]:
    name = (scope or "").strip().lower()
    chapters = []
    for chapter in tree["chapters"]:
        chapters.append(
            {
                "id": chapter["id"],
                "title": chapter["title"],
                "scene_ids": [scene["id"] for scene in chapter["scenes"]],
            }
        )
    if name == "project":
        return chapters
    if name == "chapter":
        match = [chapter for chapter in chapters if chapter["id"] == chapter_id]
        if not match:
            raise PasteItError("Unknown chapter", 404)
        return match
    if name == "scene":
        for chapter in chapters:
            if scene_id in chapter["scene_ids"]:
                return [{**chapter, "scene_ids": [scene_id]}]
        raise PasteItError("Unknown scene", 404)
    raise PasteItError("Export scope is this scene, this chapter, or the project")


def _concat(paths: list[Path], dest: Path, channels: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if len(paths) == 1 and channels == 1:
        if Path(paths[0]).resolve() != dest.resolve():
            shutil.copyfile(paths[0], dest)
        return
    listing = dest.with_suffix(".txt")
    lines = []
    for path in paths:
        escaped = path.resolve().as_posix().replace("'", r"'\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
    ]
    if channels == 1:
        command += ["-c", "copy", str(dest)]
    else:
        command += ["-ar", "48000", "-ac", str(channels), str(dest)]
    _ffmpeg(command)
    listing.unlink(missing_ok=True)


def _encode_mp3(program: Path, dest: Path, title: str, artist: str, album: str) -> None:
    _ffmpeg(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(program),
            "-c:a",
            "libmp3lame",
            "-q:a",
            "2",
            "-metadata",
            f"title={title}",
            "-metadata",
            f"artist={artist}",
            "-metadata",
            f"album={album}",
            str(dest),
        ]
    )


def _encode_m4b(program: Path, dest: Path, project: dict, chapters: list[dict], stereo: bool, root: Path) -> None:
    meta = dest.with_suffix(".ffmeta")
    meta.write_text(_ffmeta(project, chapters), encoding="utf-8")
    bitrate = "128k" if stereo else "96k"
    channels = "2" if stereo else "1"
    cover = Path(project.get("cover_path") or "")
    command = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(program),
        "-f",
        "ffmetadata",
        "-i",
        str(meta),
    ]
    if cover.is_file():
        command += ["-i", str(cover)]
    command += ["-map_metadata", "1", "-map", "0:a"]
    if cover.is_file():
        command += ["-map", "2", "-c:v", "copy", "-disposition:v:0", "attached_pic"]
    command += [
        "-c:a",
        "aac",
        "-b:a",
        bitrate,
        "-ac",
        channels,
        "-ar",
        "48000",
        "-f",
        "ipod",
        str(dest),
    ]
    try:
        _ffmpeg(command)
    finally:
        meta.unlink(missing_ok=True)


def _ffmeta(project: dict, chapters: list[dict]) -> str:
    lines = [
        ";FFMETADATA1",
        f"title={_escape(project.get('title') or '')}",
        f"artist={_escape(project.get('author') or '')}",
        f"album={_escape(project.get('title') or '')}",
        "",
    ]
    for chapter in chapters:
        lines.extend(
            [
                "[CHAPTER]",
                "TIMEBASE=1/1000",
                f"START={int(round(chapter['start'] * 1000))}",
                f"END={max(int(round(chapter['end'] * 1000)), int(round(chapter['start'] * 1000)) + 1)}",
                f"title={_escape(chapter['title'])}",
                "",
            ]
        )
    return "\n".join(lines)


def _tags(project: dict, scope: str, chapters: list[dict], scene_id: str | None, store: Store) -> tuple[str, str, str]:
    author = project.get("author") or ""
    title = project.get("title") or ""
    album = title
    if scope == "chapter" and chapters:
        album = chapters[0]["title"]
    elif scope == "scene" and scene_id:
        title = store.get_scene(scene_id)["title"]
    return title, author, album


def _used_keys(store: Store, cache: AudioCache) -> set[str]:
    keys: set[str] = set()
    for project in store.list_projects():
        keys.update(_project_keys(store, project["id"], cache))
    return keys


def _project_keys(store: Store, project_id: str, cache: AudioCache) -> set[str]:
    from pasteit.render import plan_text

    keys: set[str] = set()
    for scene in store.project_scenes(project_id):
        if not (scene.get("draft") or "").strip():
            continue
        for chunk in plan_text(store, project_id, scene["draft"], cache):
            keys.add(chunk.key)
    return keys


def _channels(path: Path) -> int:
    proc = _ffmpeg(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=channels",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
    )
    try:
        return int(proc.stdout.decode().strip() or "1")
    except ValueError:
        return 1


def _extension(fmt: str) -> str:
    return "m4b" if fmt.strip().lower() == "m4b" else "mp3"


def _escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace("=", "\\=").replace("#", "\\#").replace(";", "\\;")


def _ffmpeg(command: list[str], check: bool = True) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(command, capture_output=True, timeout=40 * 60)
    except FileNotFoundError as exc:
        raise PasteItError("ffmpeg is not available") from exc
    except subprocess.TimeoutExpired as exc:
        raise PasteItError("Export took too long") from exc
    if check and proc.returncode != 0:
        detail = proc.stderr.decode(errors="replace").strip()[-240:]
        raise PasteItError(detail or "ffmpeg failed")
    return proc


def _emit(publish, payload: dict) -> None:
    if publish:
        publish(payload)
