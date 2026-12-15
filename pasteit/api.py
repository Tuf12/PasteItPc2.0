"""Studio HTTP API. This process does not import torch.

Routes are thin. They check a body, call the same functions the MCP
tools call, and return JSON. Speech, export, and take jobs run on
background threads and report through the event hub.

The built React app is served from pasteit/static when that folder
exists. Until a build is there, the root page says how to make one.
"""

from __future__ import annotations

import asyncio
import mimetypes
import os
import signal

mimetypes.add_type("application/manifest+json", ".webmanifest")
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from pasteit import __version__
from pasteit.data import ensure_data_dir
from pasteit.errors import PasteItError
from pasteit.events import Hub
from pasteit.mcp_server import (
    create_chapter,
    create_project,
    create_scene,
    delete_chapter,
    delete_project,
    delete_scene,
    focus_scene,
    get_studio_state,
    import_file,
    import_library,
    list_projects,
    list_tree,
    mount_mcp,
    move_scene,
    open_project,
    reorder_chapters,
    assign_voice,
    cancel_speech,
    create_character,
    delete_character,
    get_lexicon,
    get_player_state,
    list_catalog_voices,
    list_roster,
    merge_characters,
    parse_draft,
    empty_previews,
    player_control,
    read_scene,
    rename_node,
    replace_range,
    revert_scene,
    render,
    search_project,
    set_lexicon,
    speak_selection,
    speech_status,
    clone_test,
    create_take_from_catalog,
    create_take_from_file,
    discard_take,
    preview_take,
    save_voice,
    set_take_pace,
    set_take_pitch,
    set_take_space,
    trim_take,
    clear_project_lines,
    delete_unused_lines,
    export_audio,
    export_status,
    get_ambient_bed,
    set_ambient_bed,
    update_character,
    update_project,
    write_scene,
)
from pasteit.cache import AudioCache
from pasteit.player import Player
from pasteit.preview import PreviewGate, safe_cache_file
from pasteit.runner import Runner
from pasteit.store import Store
from pasteit.export import ExportBook, assemble
from pasteit.takes import TakeBook

STATIC_DIR = Path(__file__).resolve().parent / "static"

_FALLBACK_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>PasteIt Studio</title>
</head>
<body>
  <p>PasteIt Studio has no built page yet. From the web folder, run npm install and npm run build.</p>
</body>
</html>
"""


def _take_body(take: dict) -> dict:
    return take


def _phone_document_redirect(request: Request) -> RedirectResponse | None:
    """Send a phone page load from the http address to the https one."""
    origin = getattr(request.app.state, "phone_https", None)
    phone_host = getattr(request.app.state, "phone_host", None)
    if not origin or not phone_host or request.method != "GET":
        return None
    if request.headers.get("sec-fetch-mode") != "navigate":
        return None
    if request.headers.get("sec-fetch-dest") not in (None, "document"):
        return None
    host = request.headers.get("host", "").split(":")[0].lower()
    secure_host = origin.split("://", 1)[-1].split("/")[0].split(":")[0].lower()
    # Already on https: never redirect (old code redirected secure_host -> itself = loop).
    if host == secure_host:
        return None
    if host != str(phone_host).lower():
        return None
    target = origin.rstrip("/") + request.url.path
    if request.url.query:
        target += "?" + request.url.query
    return RedirectResponse(target, status_code=302)


def stop_speech_processes(pids: set[int]) -> None:
    """Stop speech processes this studio started. Phase 0 starts none."""
    for pid in list(pids):
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        except OSError:
            pass
    pids.clear()


# Request bodies. Field names match the MCP tool arguments so the
# browser and a desktop agent hit the same checks.
class ProjectBody(BaseModel):
    title: str
    author: str = ""
    default_engine: str = "kokoro"


class ProjectPatch(BaseModel):
    title: str | None = None
    author: str | None = None
    cover_path: str | None = None
    default_engine: str | None = None
    same_speaker_gap_ms: int | None = None
    speaker_change_gap_ms: int | None = None


class ChapterBody(BaseModel):
    title: str
    position: int | None = None


class SceneBody(BaseModel):
    title: str
    draft: str = ""
    position: int | None = None


class RenameBody(BaseModel):
    kind: str
    id: str
    title: str


class MoveBody(BaseModel):
    chapter_id: str
    position: int | None = None


class ReorderBody(BaseModel):
    chapter_ids: list[str]


class FocusBody(BaseModel):
    project_id: str | None = None
    chapter_id: str | None = None
    scene_id: str | None = None


class ImportBody(BaseModel):
    path: str
    project_id: str | None = None
    chapter_id: str | None = None
    scene_id: str | None = None


class LibraryBody(BaseModel):
    path: str


class DraftBody(BaseModel):
    draft: str = ""
    revision: str | None = None
    force: bool = False


class RangeBody(BaseModel):
    text: str = ""
    revision: str | None = None
    force: bool = False
    start_line: int | None = None
    end_line: int | None = None
    start: int | None = None
    end: int | None = None


class RevertBody(BaseModel):
    revision: str | None = None


class ParseBody(BaseModel):
    text: str = ""
    project_id: str | None = None


class LineBody(BaseModel):
    engine: str
    text: str
    voice: str | None = None
    speed: float = 1.0


class CharacterBody(BaseModel):
    name: str
    engine: str | None = None
    voice_id: str = ""
    color: str = ""
    delivery_instructions: str = ""
    reference_wav_path: str = ""


class CharacterPatch(BaseModel):
    name: str | None = None
    engine: str | None = None
    voice_id: str | None = None
    color: str | None = None
    delivery_instructions: str | None = None
    reference_wav_path: str | None = None


class MergeBody(BaseModel):
    source: str
    target: str


class VoiceBody(BaseModel):
    voice_id: str
    engine: str | None = None
    reference_wav_path: str | None = None


class LexiconBody(BaseModel):
    written: str
    spoken: str = ""


class PlayerReport(BaseModel):
    scene_id: str | None = None
    playing: bool | None = None
    time: float | None = None
    duration: float | None = None
    rate: float | None = None
    loop: bool | None = None
    volume: float | None = None
    muted: bool | None = None
    follow: bool | None = None
    assembly: str | None = None
    chapter_id: str | None = None


class SpeakBody(BaseModel):
    text: str
    line: int = 1
    loop: bool = False


class PlayerCommand(BaseModel):
    action: str
    time: float | None = None
    rate: float | None = None
    loop: bool | None = None
    seconds: float = 5


class TakeCatalogBody(BaseModel):
    engine: str
    voice_id: str = ""
    text: str = ""
    project_id: str = ""
    character: str = ""


class TakeTrimBody(BaseModel):
    start: float | None = None
    end: float | None = None
    silence: bool = False


class TakePitchBody(BaseModel):
    semitones: float


class TakePaceBody(BaseModel):
    pace: float


class TakeSpaceBody(BaseModel):
    preset: str


class TakeBassBody(BaseModel):
    bass: float


class TakeTrebleBody(BaseModel):
    treble: float


class TakeQuiverBody(BaseModel):
    quiver: float


class TakeFormantBody(BaseModel):
    formant: bool


class TakeCloneBody(BaseModel):
    engine: str
    text: str = ""


class TakeSaveBody(BaseModel):
    name: str = ""


class AuditionBody(BaseModel):
    engine: str
    voice_id: str = ""
    text: str = ""
    speed: float = 1.0
    play: bool = True


class BedBody(BaseModel):
    duck_db: float | None = None
    duck_release_ms: int | None = None
    clear: bool = False


class ExportBody(BaseModel):
    scope: str
    format: str
    scene_id: str | None = None
    chapter_id: str | None = None
    include_bed: bool = False


class PlaybackBody(BaseModel):
    scope: str
    chapter_id: str | None = None


async def _close_events_on_exit(app: FastAPI) -> None:
    """Drop studio event streams as soon as the process is asked to stop.

    Those streams stay open for the life of a tab. Uvicorn will not finish
    shutting down while they are open, and a second Ctrl+C still waits on them.
    """
    server = getattr(app.state, "server", None)
    if server is None:
        return
    while not server.should_exit:
        await asyncio.sleep(0.1)
    while True:
        app.state.hub.close()
        await asyncio.sleep(0.1)


def create_app(data_dir: Path) -> FastAPI:
    """Wire the store, the GPU seat, the caches, and every route.

    line_cache is the scene render. preview_cache is highlight-to-speak.
    They stay separate so a preview cannot be mistaken for a finished line.
    """
    root = ensure_data_dir(data_dir)
    store = Store(root / "studio.sqlite")
    hub = Hub()
    store.add_listener(hub.publish)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher = asyncio.create_task(_close_events_on_exit(app))
        session = getattr(app.state, "mcp_session", None)
        try:
            if session is not None:
                async with session.run():
                    yield
            else:
                yield
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher
            app.state.hub.close()
            app.state.runner.shutdown()
            stop_speech_processes(app.state.speech_pids)
            app.state.store.close()

    app = FastAPI(title="PasteIt Studio", version=__version__, lifespan=lifespan)

    @app.middleware("http")
    async def redirect_phone_to_https(request: Request, call_next):
        # Android only opens the microphone on the https phone page.
        # API calls stay on the address that started them.
        redirect = _phone_document_redirect(request)
        if redirect is not None:
            return redirect
        return await call_next(request)
    runner = Runner(on_change=hub.publish)
    line_cache = AudioCache(root / "cache" / "lines")
    preview_cache = AudioCache(root / "cache" / "previews")
    previews = PreviewGate()
    app.state.data_dir = root
    app.state.store = store
    app.state.hub = hub
    app.state.runner = runner
    app.state.line_cache = line_cache
    app.state.preview_cache = preview_cache
    app.state.previews = previews
    app.state.render_state = {"active": False, "queue": 0, "line": None, "scene_id": None}
    app.state.player = Player()
    app.state.takes = TakeBook(root)
    app.state.exports = ExportBook(root)
    app.state.speech_pids = set()
    mount_mcp(app)

    @app.exception_handler(PasteItError)
    def pasteit_error(_request, exc: PasteItError) -> JSONResponse:
        return JSONResponse({"detail": str(exc), **exc.extra}, status_code=exc.status)

    # The window launcher treats a 200 here as "a studio is already up".
    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__}

    def publish_render(event: dict) -> None:
        app.state.render_state = {
            "active": bool(event.get("active")),
            "queue": int(event.get("queue") or 0),
            "line": event.get("line"),
            "scene_id": event.get("scene_id"),
        }
        hub.publish(event)

    def speak_chunk(chunk) -> bytes:
        return runner.speak(chunk.engine, chunk.spoken, voice=chunk.voice, extra=chunk.request() or None)

    # Open scene, model pill, and whether a render is painting a line.
    @app.get("/api/studio")
    def studio() -> dict:
        body = get_studio_state(store)
        body.update(runner.pill())
        job = app.state.render_state
        if job.get("active"):
            body["queue"] = job.get("queue") or 0
        body["rendering_line"] = job.get("line") if job.get("active") else None
        body["rendering_scene"] = job.get("scene_id") if job.get("active") else None
        scene_id = body.get("scene_id")
        body["audio_url"] = None
        path = Path("")
        if scene_id:
            try:
                scene = store.get_scene(scene_id)
            except PasteItError:
                scene = None
            path = Path((scene or {}).get("rendered_audio_path") or "")
        if path.is_file():
            body["audio_url"] = f"/api/scenes/{scene_id}/audio"
        origin = getattr(app.state, "phone_https", None)
        if origin:
            body["phone_https"] = origin
        return body

    # The browser owns the <audio> element. These routes only share
    # play, pause, seek, and the last reported position.
    @app.get("/api/player")
    def player_state() -> dict:
        return get_player_state(app.state.player)

    @app.post("/api/player")
    def player_report(body: PlayerReport) -> dict:
        return app.state.player.report(**body.model_dump(exclude_unset=True))

    @app.post("/api/player/control")
    def player_command(body: PlayerCommand) -> dict:
        command = player_control(
            app.state.player,
            store,
            body.action,
            time=body.time,
            rate=body.rate,
            loop=body.loop,
            seconds=body.seconds,
        )
        hub.publish(command)
        return command

    # Which engine is resident, how many jobs are waiting, and cancel.
    @app.get("/api/speech/status")
    def speech_status_route() -> dict:
        return speech_status(runner)

    @app.post("/api/speech/cancel")
    def speech_cancel() -> dict:
        return cancel_speech(runner)

    @app.get("/api/speech/voices")
    def speech_voices(engine: str | None = None) -> dict:
        return list_catalog_voices(engine)

    @app.post("/api/speech/line")
    def speech_line(body: LineBody) -> Response:
        audio = runner.speak(body.engine, body.text, voice=body.voice, speed=body.speed)
        return Response(content=audio, media_type="audio/wav")

    # Project tree: projects, chapters, scenes, focus, and import.
    @app.get("/api/projects")
    def projects() -> dict:
        return {"projects": list_projects(store)}

    @app.post("/api/projects")
    def post_project(body: ProjectBody) -> dict:
        return create_project(store, body.title, author=body.author, default_engine=body.default_engine)

    @app.post("/api/projects/{project_id}/open")
    def post_open(project_id: str) -> dict:
        return open_project(store, project_id)

    @app.patch("/api/projects/{project_id}")
    def patch_project(project_id: str, body: ProjectPatch) -> dict:
        return update_project(store, project_id, **body.model_dump(exclude_unset=True))

    @app.delete("/api/projects/{project_id}")
    def remove_project(project_id: str) -> dict:
        return delete_project(store, project_id)

    @app.get("/api/projects/{project_id}/tree")
    def project_tree(project_id: str) -> dict:
        return list_tree(store, project_id)

    @app.post("/api/projects/{project_id}/chapters")
    def post_chapter(project_id: str, body: ChapterBody) -> dict:
        return create_chapter(store, project_id, body.title, position=body.position)

    @app.post("/api/projects/{project_id}/chapters/reorder")
    def post_reorder(project_id: str, body: ReorderBody) -> dict:
        return reorder_chapters(store, project_id, body.chapter_ids)

    @app.post("/api/projects/{project_id}/chapters/{chapter_id}/scenes")
    def post_scene(project_id: str, chapter_id: str, body: SceneBody) -> dict:
        return create_scene(
            store,
            project_id,
            chapter_id,
            body.title,
            draft=body.draft,
            position=body.position,
        )

    @app.delete("/api/chapters/{chapter_id}")
    def remove_chapter(chapter_id: str) -> dict:
        return delete_chapter(store, chapter_id)

    @app.get("/api/scenes/{scene_id}")
    def scene(scene_id: str) -> dict:
        return store.get_scene(scene_id)

    @app.post("/api/scenes/{scene_id}/move")
    def post_move(scene_id: str, body: MoveBody) -> dict:
        return move_scene(store, scene_id, body.chapter_id, position=body.position)

    @app.delete("/api/scenes/{scene_id}")
    def remove_scene(scene_id: str) -> dict:
        return delete_scene(store, scene_id)

    @app.post("/api/rename")
    def post_rename(body: RenameBody) -> dict:
        return rename_node(store, body.kind, body.id, body.title)

    @app.post("/api/focus")
    def post_focus(body: FocusBody) -> dict:
        return focus_scene(
            store,
            project_id=body.project_id,
            chapter_id=body.chapter_id,
            scene_id=body.scene_id,
        )

    @app.post("/api/import")
    def post_import(body: ImportBody) -> dict:
        return import_file(
            store,
            body.path,
            project_id=body.project_id,
            chapter_id=body.chapter_id,
            scene_id=body.scene_id,
        )

    @app.post("/api/import/library")
    def post_library(body: LibraryBody) -> dict:
        return import_library(store, body.path)

    # Manuscript, painted speaker colors, rendered audio, and neighbors.
    @app.get("/api/scenes/{scene_id}/script")
    def scene_script(scene_id: str) -> dict:
        return read_scene(store, scene_id, cache=line_cache)

    @app.get("/api/scenes/{scene_id}/audio")
    def scene_audio(scene_id: str) -> FileResponse:
        scene = store.get_scene(scene_id)
        path = Path(scene.get("rendered_audio_path") or "")
        if not path.is_file():
            raise PasteItError("This scene has not been rendered", 404)
        return FileResponse(path, media_type="audio/wav")

    # Render speaks only cache misses, then joins one 48 kHz WAV.
    @app.post("/api/scenes/{scene_id}/render")
    def post_render(scene_id: str) -> dict:
        previews.cancel()
        runner.cancel()
        scene = store.get_scene(scene_id)
        folder = root / "renders" / scene["project_id"]
        folder.mkdir(parents=True, exist_ok=True)
        return render(
            store,
            scene_id,
            cache=line_cache,
            speak=speak_chunk,
            dest_wav=folder / f"{scene_id}.wav",
            dest_timeline=folder / f"{scene_id}.timeline.json",
            resident=runner.status().get("engine"),
            publish=publish_render,
        )

    # Highlight-to-speak. Writes cache/previews, never the scene file.
    @app.post("/api/scenes/{scene_id}/speak")
    def post_speak(scene_id: str, body: SpeakBody) -> dict:
        previews.cancel()
        runner.cancel()
        return speak_selection(
            store,
            scene_id,
            body.text,
            line=body.line,
            loop=body.loop,
            line_cache=line_cache,
            preview_cache=preview_cache,
            speak=speak_chunk,
            publish=hub.publish,
            gate=previews,
        )

    @app.post("/api/previews/empty")
    def post_empty_previews() -> dict:
        return empty_previews(preview_cache)

    @app.get("/api/audio/{kind}/{key}")
    def cached_audio(kind: str, key: str) -> FileResponse:
        cache = line_cache if kind == "lines" else preview_cache if kind == "previews" else None
        if cache is None:
            raise PasteItError("Unknown audio", 404)
        return FileResponse(safe_cache_file(cache, key), media_type="audio/wav")

    # Character cards, voice assignment, and the project lexicon.
    @app.get("/api/projects/{project_id}/roster")
    def project_roster(project_id: str) -> dict:
        return list_roster(store, project_id)

    @app.post("/api/projects/{project_id}/characters")
    def post_character(project_id: str, body: CharacterBody) -> dict:
        return create_character(
            store,
            project_id,
            body.name,
            engine=body.engine,
            voice_id=body.voice_id,
            color=body.color,
            delivery_instructions=body.delivery_instructions,
            reference_wav_path=body.reference_wav_path,
        )

    @app.patch("/api/projects/{project_id}/characters/{name}")
    def patch_character(project_id: str, name: str, body: CharacterPatch) -> dict:
        return update_character(store, project_id, name, **body.model_dump(exclude_unset=True))

    @app.delete("/api/projects/{project_id}/characters/{name}")
    def remove_character(project_id: str, name: str) -> dict:
        return delete_character(store, project_id, name)

    @app.post("/api/projects/{project_id}/characters/merge")
    def post_merge(project_id: str, body: MergeBody) -> dict:
        return merge_characters(store, project_id, body.source, body.target)

    @app.post("/api/projects/{project_id}/characters/{name}/voice")
    def post_voice(project_id: str, name: str, body: VoiceBody) -> dict:
        return assign_voice(
            store,
            project_id,
            name,
            body.voice_id,
            engine=body.engine,
            reference_wav_path=body.reference_wav_path,
        )

    @app.get("/api/projects/{project_id}/lexicon")
    def project_lexicon(project_id: str) -> dict:
        return get_lexicon(store, project_id)

    @app.post("/api/projects/{project_id}/lexicon")
    def post_lexicon(project_id: str, body: LexiconBody) -> dict:
        return set_lexicon(store, project_id, body.written, body.spoken)

    takes = app.state.takes

    def speak_plain(engine: str, text: str, voice: str) -> bytes:
        return runner.speak(engine, text, voice or None)

    def speak_reference(engine: str, text: str, voice: str, reference: str) -> bytes:
        extra = {"reference_wav_path": reference} if reference else None
        return runner.speak(engine, text, voice, extra=extra)

    @app.post("/api/speech/audition")
    def post_audition(body: AuditionBody) -> dict:
        import hashlib
        from pasteit.fx import probe_duration

        engine = (body.engine or "").strip()
        voice = (body.voice_id or "").strip()
        phrase = (body.text or "").strip() or "Hello, this is a plain test of the voice."
        key = hashlib.sha256(f"audition:{engine}:{voice}:{body.speed}:{phrase}".encode()).hexdigest()[:32]
        if not preview_cache.has(key):
            audio = runner.speak(engine, phrase, voice=voice or None, speed=float(body.speed or 1.0))
            if not audio:
                raise PasteItError("The speech engine returned no audio")
            preview_cache.put_bytes(key, audio)
        url = f"/api/audio/previews/{key}"
        path = preview_cache.path_for(key)
        duration = probe_duration(path) if path.is_file() else 0.0
        if body.play:
            hub.publish({"type": "clip", "url": url, "loop": False})
        return {
            "url": url,
            "engine": engine,
            "voice_id": voice,
            "text": phrase,
            "duration": duration,
            "played": bool(body.play),
        }

    @app.get("/api/clones")
    def get_clones() -> dict:
        return {"clones": takes.list_clones()}

    @app.delete("/api/clones/{project_id}/{filename}")
    def delete_clone_file(project_id: str, filename: str) -> dict:
        return takes.delete_clone(filename.removesuffix(".wav"), project_id=project_id)

    # Cloning station. Pitch, pace, and space are ffmpeg. Save is
    # the only call that writes a character's reference clip.
    @app.get("/api/clones/{project_id}/{filename}")
    def get_clone_file(project_id: str, filename: str) -> FileResponse:
        path = (root / "voices" / "clones" / project_id / filename).resolve()
        clones_root = (root / "voices" / "clones").resolve()
        if clones_root not in path.parents or not path.is_file():
            raise HTTPException(status_code=404, detail="Clone audio not found")
        return FileResponse(path, media_type="audio/wav")

    @app.post("/api/projects/{project_id}/characters/{name}/takes/file")
    async def post_take_file(project_id: str, name: str, request: Request) -> dict:
        data = await request.body()
        if len(data) > 25_000_000:
            raise PasteItError("That take is too large")
        inbox = root / "takes" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        raw = inbox / f"{os.urandom(8).hex()}.bin"
        raw.write_bytes(data)
        try:
            return _take_body(create_take_from_file(store, project_id, name, str(raw), takes))
        finally:
            raw.unlink(missing_ok=True)

    @app.post("/api/takes/file")
    async def post_take_file_free(request: Request) -> dict:
        data = await request.body()
        if len(data) > 25_000_000:
            raise PasteItError("That take is too large")
        inbox = root / "takes" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        raw = inbox / f"{os.urandom(8).hex()}.bin"
        raw.write_bytes(data)
        try:
            return _take_body(create_take_from_file(store, "library", "custom", str(raw), takes))
        finally:
            raw.unlink(missing_ok=True)

    @app.post("/api/projects/{project_id}/characters/{name}/takes/catalog")
    def post_take_catalog(project_id: str, name: str, body: TakeCatalogBody) -> dict:
        previews.cancel()
        runner.cancel()
        return create_take_from_catalog(
            store,
            project_id,
            name,
            body.engine,
            body.voice_id,
            takes,
            speak_plain,
            text=body.text,
            publish=hub.publish,
        )

    @app.post("/api/takes/catalog")
    def post_take_catalog_free(body: TakeCatalogBody) -> dict:
        previews.cancel()
        runner.cancel()
        return create_take_from_catalog(
            store,
            body.project_id or "library",
            body.character or "custom",
            body.engine,
            body.voice_id,
            takes,
            speak_plain,
            text=body.text,
            publish=hub.publish,
        )

    @app.get("/api/takes/{take_id}")
    def get_take_route(take_id: str) -> dict:
        return _take_body(takes.describe(take_id))

    @app.get("/api/takes/jobs/{job_id}")
    def get_take_job_route(job_id: str) -> dict:
        return takes.get_job(job_id)

    @app.post("/api/takes/{take_id}/trim")
    def post_trim(take_id: str, body: TakeTrimBody) -> dict:
        return _take_body(trim_take(takes, take_id, start=body.start, end=body.end, silence=body.silence))

    @app.post("/api/takes/{take_id}/pitch")
    def post_pitch(take_id: str, body: TakePitchBody) -> dict:
        return _take_body(set_take_pitch(takes, take_id, body.semitones))

    @app.post("/api/takes/{take_id}/pace")
    def post_pace(take_id: str, body: TakePaceBody) -> dict:
        return _take_body(set_take_pace(takes, take_id, body.pace))

    @app.post("/api/takes/{take_id}/space")
    def post_space(take_id: str, body: TakeSpaceBody) -> dict:
        return _take_body(set_take_space(takes, take_id, body.preset))

    @app.post("/api/takes/{take_id}/bass")
    def post_bass(take_id: str, body: TakeBassBody) -> dict:
        return _take_body(takes.set_bass(take_id, body.bass))

    @app.post("/api/takes/{take_id}/treble")
    def post_treble(take_id: str, body: TakeTrebleBody) -> dict:
        return _take_body(takes.set_treble(take_id, body.treble))

    @app.post("/api/takes/{take_id}/quiver")
    def post_quiver(take_id: str, body: TakeQuiverBody) -> dict:
        return _take_body(takes.set_quiver(take_id, body.quiver))

    @app.post("/api/takes/{take_id}/formant")
    def post_formant(take_id: str, body: TakeFormantBody) -> dict:
        return _take_body(takes.set_formant(take_id, body.formant))

    @app.post("/api/takes/{take_id}/preview")
    def post_take_preview(take_id: str) -> dict:
        return _take_body(preview_take(takes, take_id))

    @app.post("/api/takes/{take_id}/clone")
    def post_clone(take_id: str, body: TakeCloneBody) -> dict:
        previews.cancel()
        runner.cancel()
        return clone_test(takes, take_id, body.engine, speak_reference, text=body.text, publish=hub.publish)

    @app.post("/api/takes/{take_id}/save")
    def post_save_voice(take_id: str, body: TakeSaveBody | None = None) -> dict:
        return save_voice(store, takes, take_id, name=(body.name if body else ""))

    @app.delete("/api/takes/{take_id}")
    def delete_take(take_id: str) -> dict:
        return discard_take(takes, take_id)

    exports = app.state.exports

    # Ambient bed under a scene, and MP3 / chaptered M4B export.
    # Export reads renders that are already on disk. It does not speak.
    @app.get("/api/scenes/{scene_id}/bed")
    def scene_bed(scene_id: str) -> dict:
        return get_ambient_bed(store, scene_id)

    @app.post("/api/scenes/{scene_id}/bed")
    async def post_bed(scene_id: str, request: Request) -> dict:
        content = request.headers.get("content-type", "")
        if content.startswith("application/json"):
            payload = BedBody.model_validate_json(await request.body() or b"{}")
            return set_ambient_bed(
                store,
                scene_id,
                duck_db=payload.duck_db,
                duck_release_ms=payload.duck_release_ms,
                clear=payload.clear,
                root=root,
            )
        data = await request.body()
        if len(data) > 40_000_000:
            raise PasteItError("That bed is too large")
        inbox = root / "beds" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        suffix = ".mp3" if "mpeg" in content or "mp3" in content else ".wav"
        raw = inbox / f"{os.urandom(8).hex()}{suffix}"
        raw.write_bytes(data)
        try:
            return set_ambient_bed(store, scene_id, path=str(raw), root=root)
        finally:
            raw.unlink(missing_ok=True)

    @app.delete("/api/scenes/{scene_id}/bed")
    def delete_bed(scene_id: str) -> dict:
        return set_ambient_bed(store, scene_id, clear=True)

    @app.get("/api/scenes/{scene_id}/bed/audio")
    def bed_audio(scene_id: str) -> FileResponse:
        scene = store.get_scene(scene_id)
        path = Path(scene.get("ambient_bed_path") or "")
        if not path.is_file():
            raise PasteItError("This scene has no bed", 404)
        media = "audio/mpeg" if path.suffix.lower() == ".mp3" else "audio/wav"
        return FileResponse(path, media_type=media, headers={"Cache-Control": "no-store"})

    @app.post("/api/projects/{project_id}/export")
    def post_export(project_id: str, body: ExportBody) -> dict:
        return export_audio(
            store,
            project_id,
            body.scope,
            body.format,
            exports,
            scene_id=body.scene_id or None,
            chapter_id=body.chapter_id or None,
            include_bed=body.include_bed,
            publish=hub.publish,
        )

    @app.get("/api/exports/{job_id}")
    def get_export(job_id: str) -> dict:
        return export_status(exports, job_id)

    @app.get("/api/exports/{job_id}/file")
    def export_file(job_id: str) -> FileResponse:
        path = exports.file(job_id)
        media = "audio/mp4" if path.suffix == ".m4b" else "audio/mpeg"
        return FileResponse(path, media_type=media, filename=path.name)

    @app.post("/api/projects/{project_id}/playback")
    def post_playback(project_id: str, body: PlaybackBody) -> dict:
        info = assemble(store, root, project_id, body.scope, chapter_id=body.chapter_id)
        info.pop("path", None)
        return info

    @app.get("/api/playback/{project_id}/{name}")
    def playback_audio(project_id: str, name: str) -> FileResponse:
        if "/" in name or ".." in name or not name.endswith(".wav"):
            raise PasteItError("Unknown playback", 404)
        path = (root / "playback" / project_id / name).resolve()
        folder = (root / "playback" / project_id).resolve()
        if folder not in path.parents or not path.is_file():
            raise PasteItError("That playback is not ready", 404)
        return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})

    @app.post("/api/projects/{project_id}/lines/unused")
    def post_unused(project_id: str) -> dict:
        return delete_unused_lines(store, line_cache, project_id)

    @app.post("/api/projects/{project_id}/lines/clear")
    def post_clear_lines(project_id: str) -> dict:
        return clear_project_lines(store, line_cache, project_id)

    @app.get("/api/takes/{take_id}/audio/{kind}")
    def take_audio(take_id: str, kind: str) -> FileResponse:
        return FileResponse(
            takes.audio_file(take_id, kind),
            media_type="audio/wav",
            headers={"Cache-Control": "no-store"},
        )

    # Draft writes carry a revision token. A mismatch is a 409 so two
    # editors (the page and a desktop agent) do not silently clobber.
    @app.post("/api/scenes/{scene_id}/write")
    def post_write(scene_id: str, body: DraftBody) -> dict:
        return write_scene(store, scene_id, body.draft, revision=body.revision, force=body.force)

    @app.post("/api/scenes/{scene_id}/replace")
    def post_replace(scene_id: str, body: RangeBody) -> dict:
        return replace_range(
            store,
            scene_id,
            body.text,
            revision=body.revision,
            force=body.force,
            start_line=body.start_line,
            end_line=body.end_line,
            start=body.start,
            end=body.end,
        )

    @app.post("/api/scenes/{scene_id}/revert")
    def post_revert(scene_id: str, body: RevertBody) -> dict:
        return revert_scene(store, scene_id, revision=body.revision)

    @app.get("/api/projects/{project_id}/search")
    def project_search(project_id: str, q: str) -> dict:
        return search_project(store, project_id, q)

    @app.post("/api/parse")
    def post_parse(body: ParseBody) -> dict:
        return parse_draft(store, body.text, project_id=body.project_id, cache=line_cache)

    # One SSE stream per open tab. Store, speech, render, and player
    # events arrive here. The tab refetches; it does not poll.
    @app.get("/api/events")
    async def events():
        return StreamingResponse(
            hub.stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    index = STATIC_DIR / "index.html"
    if index.is_file():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="studio")
    else:

        @app.get("/", response_class=HTMLResponse)
        def missing_studio() -> str:
            return _FALLBACK_PAGE

    return app
