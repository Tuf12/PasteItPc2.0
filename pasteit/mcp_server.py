"""Studio tools, published over Streamable HTTP at /mcp.

A desktop agent drives the studio through these functions. They are
the same calls the HTTP routes use, so the page and the agent cannot
drift apart. store, runner, and the speak callbacks are injected.
The agent never sees those arguments.
"""

from __future__ import annotations

import inspect
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI

from pasteit.drafts import paint_lines, read_scene as read_scene_record, search_project as search_project_record
from pasteit.errors import PasteItError
from pasteit.store import Store
from pasteit.voice_catalog import list_chatterbox_voices, list_kokoro_voices, list_vox_voices, voices_for_engine


@dataclass(frozen=True)
class Tool:
    """One MCP tool. read_only and destructive become protocol hints."""
    name: str
    fn: Callable
    read_only: bool = False
    destructive: bool = False

    def hints(self) -> dict:
        hints: dict[str, bool] = {}
        if self.read_only:
            hints["readOnlyHint"] = True
        if self.destructive:
            hints["destructiveHint"] = True
        return hints


def list_projects(store: Store) -> list[dict]:
    return store.list_projects()


def open_project(store: Store, project_id: str) -> dict:
    return store.open_project(project_id)


def create_project(store: Store, title: str, author: str = "", default_engine: str = "kokoro") -> dict:
    return store.create_project(title, author=author, default_engine=default_engine)


def update_project(store: Store, project_id: str, **fields: object) -> dict:
    return store.update_project(project_id, **fields)


def delete_project(store: Store, project_id: str) -> dict:
    return store.delete_project(project_id)


def list_tree(store: Store, project_id: str) -> dict:
    return store.list_tree(project_id)


def create_chapter(store: Store, project_id: str, title: str, position: int | None = None) -> dict:
    return store.create_chapter(project_id, title, position=position)


def create_scene(
    store: Store,
    project_id: str,
    chapter_id: str,
    title: str,
    draft: str = "",
    position: int | None = None,
) -> dict:
    return store.create_scene(project_id, chapter_id, title, draft=draft, position=position)


def rename_node(store: Store, kind: str, node_id: str, title: str) -> dict:
    return store.rename_node(kind, node_id, title)


def move_scene(store: Store, scene_id: str, chapter_id: str, position: int | None = None) -> dict:
    return store.move_scene(scene_id, chapter_id, position=position)


def reorder_chapters(store: Store, project_id: str, chapter_ids: list[str]) -> dict:
    return store.reorder_chapters(project_id, chapter_ids)


def delete_chapter(store: Store, chapter_id: str) -> dict:
    return store.delete_chapter(chapter_id)


def delete_scene(store: Store, scene_id: str) -> dict:
    return store.delete_scene(scene_id)


def import_file(
    store: Store,
    path: str | Path,
    project_id: str | None = None,
    chapter_id: str | None = None,
    scene_id: str | None = None,
) -> dict:
    return store.import_file(Path(path), project_id=project_id, chapter_id=chapter_id, scene_id=scene_id)


def focus_scene(
    store: Store,
    project_id: str | None = None,
    chapter_id: str | None = None,
    scene_id: str | None = None,
) -> dict:
    return store.focus_scene(project_id=project_id, chapter_id=chapter_id, scene_id=scene_id)


def get_studio_state(store: Store) -> dict:
    return store.get_studio_state()


def read_scene(store: Store, scene_id: str, cache=None) -> dict:
    return read_scene_record(store, scene_id, cache)


def write_scene(store: Store, scene_id: str, draft: str, revision: str | None = None, force: bool = False) -> dict:
    scene = store.write_draft(scene_id, draft, revision=revision, force=force)
    return {"scene_id": scene["id"], "revision": scene["revision"], "draft": scene["draft"]}


def replace_range(
    store: Store,
    scene_id: str,
    text: str,
    revision: str | None = None,
    force: bool = False,
    start_line: int | None = None,
    end_line: int | None = None,
    start: int | None = None,
    end: int | None = None,
) -> dict:
    scene = store.replace_range(
        scene_id,
        text,
        revision=revision,
        force=force,
        start_line=start_line,
        end_line=end_line,
        start=start,
        end=end,
    )
    return {"scene_id": scene["id"], "revision": scene["revision"], "draft": scene["draft"]}


def revert_scene(store: Store, scene_id: str, revision: str | None = None) -> dict:
    scene = store.revert_draft(scene_id, revision=revision)
    return {"scene_id": scene["id"], "revision": scene["revision"], "draft": scene["draft"]}


def search_project(store: Store, project_id: str, query: str) -> dict:
    return search_project_record(store, project_id, query)


def parse_draft(store: Store, text: str, project_id: str | None = None, cache=None) -> dict:
    return {"lines": paint_lines(store, project_id, text, cache)}


def speech_status(runner) -> dict:
    return runner.status()


def cancel_speech(runner) -> dict:
    return runner.cancel()


def list_roster(store: Store, project_id: str) -> dict:
    return {"project_id": project_id, "characters": store.characters(project_id)}


def create_character(store: Store, project_id: str, name: str, **fields) -> dict:
    return store.create_character(project_id, name, **fields)


def update_character(store: Store, project_id: str, name: str, **fields) -> dict:
    return store.update_character(project_id, name, **fields)


def delete_character(store: Store, project_id: str, name: str) -> dict:
    return store.delete_character(project_id, name)


def merge_characters(store: Store, project_id: str, source: str, target: str) -> dict:
    return store.merge_characters(project_id, source, target)


def assign_voice(
    store: Store,
    project_id: str,
    name: str,
    voice_id: str,
    engine: str | None = None,
    reference_wav_path: str | None = None,
) -> dict:
    return store.assign_voice(
        project_id,
        name,
        voice_id,
        engine=engine,
        reference_wav_path=reference_wav_path,
    )


def get_lexicon(store: Store, project_id: str) -> dict:
    return {"project_id": project_id, "entries": store.lexicon_rows(project_id)}


def set_lexicon(store: Store, project_id: str, written: str, spoken: str = "") -> dict:
    if not (spoken or "").strip():
        return store.delete_lexicon(project_id, written)
    return store.set_lexicon(project_id, written, spoken)


def render(store: Store, scene_id: str, **job) -> dict:
    """Start a scene render and return its job id. The audio is not waited on."""
    from pasteit.render import start_render

    job_id = start_render(store, scene_id, **job)
    return {"job_id": job_id}


def get_player_state(player) -> dict:
    return player.snapshot()


def player_control(
    player,
    store: Store,
    action: str,
    time: float | None = None,
    rate: float | None = None,
    loop: bool | None = None,
    seconds: float = 5,
) -> dict:
    name = (action or "").strip().lower()
    extra: dict = {}
    if name in {"previous", "next"}:
        state = player.snapshot()
        scene_id = state.get("scene_id")
        if not scene_id:
            raise PasteItError("Nothing is loaded in the player")
        scene = store.get_scene(scene_id)
        step = -1 if name == "previous" else 1
        assembly = state.get("assembly") or "scene"
        if assembly == "project":
            from pasteit.export import chapter_starts

            marks = chapter_starts(store, scene["project_id"])
            now = float(state.get("time") or 0)
            if step > 0:
                later = [mark for mark in marks if mark > now + 0.25]
                if not later:
                    raise PasteItError("There is no chapter that way")
                extra["time"] = later[0]
            else:
                earlier = [mark for mark in marks if mark < now - 0.25]
                if not earlier:
                    raise PasteItError("There is no chapter that way")
                extra["time"] = earlier[-1]
            extra["assembly"] = "project"
        elif assembly == "chapter":
            tree = store.list_tree(scene["project_id"])
            ordered = [chapter["id"] for chapter in tree["chapters"]]
            current = state.get("chapter_id") or scene["chapter_id"]
            if current not in ordered:
                raise PasteItError("Nothing is loaded in the player")
            neighbor = ordered.index(current) + step
            if neighbor < 0 or neighbor >= len(ordered):
                raise PasteItError("There is no chapter that way")
            extra["chapter_id"] = ordered[neighbor]
            extra["assembly"] = "chapter"
        else:
            ordered = [row["id"] for row in store.project_scenes(scene["project_id"])]
            if scene_id not in ordered:
                raise PasteItError("Nothing is loaded in the player")
            neighbor = ordered.index(scene_id) + step
            if neighbor < 0 or neighbor >= len(ordered):
                raise PasteItError("There is no scene that way")
            extra["scene_id"] = ordered[neighbor]
    if name == "seek":
        extra["time"] = 0 if time is None else float(time)
    if name in {"back", "forward"}:
        extra["seconds"] = float(seconds or 5)
    if name == "rate":
        extra["rate"] = rate
    if name == "loop":
        extra["loop"] = bool(loop)
    return player.control(name, **extra)


def speak_selection(store: Store, scene_id: str, text: str, line: int = 1, loop: bool = False, **job) -> dict:
    """Start a preview and return its job id. The scene file is not written."""
    from pasteit.preview import start_selection

    job_id = start_selection(store, scene_id, text, line, loop=loop, **job)
    return {"job_id": job_id}


def empty_previews(cache) -> dict:
    return {"removed": cache.clear()}


def _emit(publish, payload: dict) -> None:
    if publish:
        try:
            publish(payload)
        except Exception:
            pass


def create_take_from_file(
    store: Store,
    project_id: str = "",
    character: str = "",
    path: str = "",
    book=None,
) -> dict:
    return book.from_file(store, project_id or "library", character or "custom", Path(path))


def create_take_from_catalog(
    store: Store,
    project_id: str = "",
    character: str = "",
    engine: str = "kokoro",
    voice_id: str = "",
    book=None,
    speak=None,
    text: str = "",
    publish=None,
) -> dict:
    """Start a catalog take and return its job id. Recording is not a tool."""
    return book.begin_catalog(
        store,
        project_id or "library",
        character or "custom",
        engine,
        voice_id,
        speak,
        publish=publish,
        text=text or None,
    )


def trim_take(book, take_id: str, start: float | None = None, end: float | None = None, silence: bool = False) -> dict:
    return book.trim(take_id, start=start, end=end, silence=silence)


def set_take_pitch(book, take_id: str, semitones: float) -> dict:
    return book.set_pitch(take_id, semitones)


def set_take_pace(book, take_id: str, pace: float) -> dict:
    return book.set_pace(take_id, pace)


def set_take_space(book, take_id: str, preset: str) -> dict:
    return book.set_space(take_id, preset)


def preview_take(book, take_id: str, play: bool = False, publish=None) -> dict:
    take = book.preview(take_id)
    if play and publish:
        _emit(publish, {"type": "clip", "url": take.get("preview_url"), "loop": False})
    return take


def clone_test(book, take_id: str, engine: str, speak, text: str = "", publish=None) -> dict:
    """Start the clone test and return its job id. The sentence is not written into a scene."""
    return book.begin_clone(take_id, engine, speak, publish=publish, text=text or None)


def save_voice(store: Store, book, take_id: str, name: str = "", project_id: str = "", character: str = "") -> dict:
    char_name = name or character or ""
    return book.save(store, take_id, name=char_name or None)


def discard_take(book, take_id: str) -> dict:
    return book.discard(take_id)


def get_ambient_bed(store: Store, scene_id: str) -> dict:
    scene = store.get_scene(scene_id)
    bed = scene.get("ambient_bed_path") or ""
    return {
        "scene_id": scene_id,
        "path": bed,
        "duck_db": scene.get("duck_db") if scene.get("duck_db") is not None else 6,
        "duck_release_ms": int(scene.get("duck_release_ms") or 200),
        "url": f"/api/scenes/{scene_id}/bed" if bed else None,
    }


def set_ambient_bed(
    store: Store,
    scene_id: str,
    path: str | None = None,
    duck_db: float | None = None,
    duck_release_ms: int | None = None,
    clear: bool = False,
    root: Path | None = None,
) -> dict:
    stored = path
    if path and not clear:
        source = Path(path)
        if root is not None and source.is_file():
            scene = store.get_scene(scene_id)
            suffix = source.suffix.lower() if source.suffix.lower() in {".wav", ".mp3"} else ".wav"
            dest = Path(root) / "beds" / scene["project_id"] / f"{scene_id}{suffix}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            if source.resolve() != dest.resolve():
                shutil.copyfile(source, dest)
            stored = str(dest)
    store.set_ambient_bed(
        scene_id,
        path=stored,
        duck_db=duck_db,
        duck_release_ms=duck_release_ms,
        clear=clear,
    )
    return get_ambient_bed(store, scene_id)


def export_audio(
    store: Store,
    project_id: str,
    scope: str,
    fmt: str,
    book,
    scene_id: str | None = None,
    chapter_id: str | None = None,
    include_bed: bool = False,
    publish=None,
) -> dict:
    """Start an export and return its job id. Cached lines are not spoken again."""
    return book.start(
        store,
        project_id,
        scope,
        fmt,
        scene_id=scene_id,
        chapter_id=chapter_id,
        include_bed=include_bed,
        publish=publish,
    )


def export_status(book, job_id: str) -> dict:
    return book.status(job_id)


def delete_unused_lines(store: Store, cache, project_id: str) -> dict:
    from pasteit.export import delete_unused_lines as sweep

    return sweep(store, cache, project_id)


def clear_project_lines(store: Store, cache, project_id: str) -> dict:
    from pasteit.export import clear_project_lines as wipe

    return wipe(store, cache, project_id)


def list_catalog_voices(engine: str | None = None) -> dict:
    if engine:
        return {"engine": engine, "voices": voices_for_engine(engine)}
    return {
        "voices": {
            "kokoro": list_kokoro_voices(),
            "voxcpm2": list_vox_voices(),
            "chatterbox": list_chatterbox_voices(),
        }
    }


def import_library(store: Store, path: str | Path) -> dict:
    """One-time copy from an old library folder. Not an MCP tool."""
    return store.import_library(Path(path))


TOOLS: tuple[Tool, ...] = (
    Tool("list_projects", list_projects, read_only=True),
    Tool("open_project", open_project),
    Tool("create_project", create_project),
    Tool("update_project", update_project),
    Tool("delete_project", delete_project, destructive=True),
    Tool("list_tree", list_tree, read_only=True),
    Tool("create_chapter", create_chapter),
    Tool("create_scene", create_scene),
    Tool("rename_node", rename_node),
    Tool("move_scene", move_scene),
    Tool("reorder_chapters", reorder_chapters),
    Tool("delete_chapter", delete_chapter, destructive=True),
    Tool("delete_scene", delete_scene, destructive=True),
    Tool("import_file", import_file),
    Tool("focus_scene", focus_scene),
    Tool("get_studio_state", get_studio_state, read_only=True),
    Tool("read_scene", read_scene, read_only=True),
    Tool("write_scene", write_scene),
    Tool("replace_range", replace_range),
    Tool("revert_scene", revert_scene),
    Tool("search_project", search_project, read_only=True),
    Tool("speech_status", speech_status, read_only=True),
    Tool("cancel_speech", cancel_speech),
    Tool("list_catalog_voices", list_catalog_voices, read_only=True),
    Tool("render", render),
    Tool("list_roster", list_roster, read_only=True),
    Tool("create_character", create_character),
    Tool("update_character", update_character),
    Tool("delete_character", delete_character, destructive=True),
    Tool("merge_characters", merge_characters),
    Tool("assign_voice", assign_voice),
    Tool("get_lexicon", get_lexicon, read_only=True),
    Tool("set_lexicon", set_lexicon),
    Tool("get_player_state", get_player_state, read_only=True),
    Tool("player_control", player_control),
    Tool("speak_selection", speak_selection),
    Tool("empty_previews", empty_previews),
    Tool("create_take_from_file", create_take_from_file),
    Tool("create_take_from_catalog", create_take_from_catalog),
    Tool("trim_take", trim_take),
    Tool("set_take_pitch", set_take_pitch),
    Tool("set_take_pace", set_take_pace),
    Tool("set_take_space", set_take_space),
    Tool("preview_take", preview_take),
    Tool("clone_test", clone_test),
    Tool("save_voice", save_voice),
    Tool("discard_take", discard_take, destructive=True),
    Tool("get_ambient_bed", get_ambient_bed, read_only=True),
    Tool("set_ambient_bed", set_ambient_bed),
    Tool("export_audio", export_audio),
    Tool("export_status", export_status, read_only=True),
    Tool("delete_unused_lines", delete_unused_lines, destructive=True),
    Tool("clear_project_lines", clear_project_lines, destructive=True),
)


_INJECTED = {
    "store",
    "runner",
    "player",
    "cache",
    "book",
    "speak",
    "publish",
    "root",
    "gate",
    "line_cache",
    "preview_cache",
}
_GPU = {"render", "speak_selection", "create_take_from_catalog", "clone_test"}
_EXTRA = {
    "create_character": ("engine", "voice_id", "color", "delivery_instructions", "reference_wav_path"),
    "update_character": ("engine", "voice_id", "color", "delivery_instructions", "reference_wav_path"),
    "update_project": (
        "title",
        "author",
        "cover_path",
        "default_engine",
        "same_speaker_gap_ms",
        "speaker_change_gap_ms",
    ),
}
_MISSING = object()
_BY_NAME = {tool.name: tool for tool in TOOLS}


def _public_signature(tool: Tool) -> inspect.Signature:
    signature = inspect.signature(tool.fn)
    params: list[inspect.Parameter] = []
    for name, param in signature.parameters.items():
        if name in _INJECTED or param.kind is inspect.Parameter.VAR_KEYWORD:
            continue
        annotation = param.annotation
        if annotation is not inspect.Parameter.empty and "Path" in getattr(annotation, "__name__", str(annotation)):
            annotation = str
        changes: dict[str, Any] = {}
        if annotation is not param.annotation:
            changes["annotation"] = annotation
        if tool.name == "export_audio" and name == "fmt":
            changes["name"] = "format"
        if changes:
            param = param.replace(**changes)
        params.append(param)
    for name in _EXTRA.get(tool.name, ()):
        annotation: Any = int | None if name.endswith("_ms") else str | None
        params.append(
            inspect.Parameter(
                name,
                inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=annotation,
            )
        )
    return signature.replace(parameters=params)


def _injected(app: FastAPI, tool_name: str, name: str, speak_plain, speak_reference):
    if name == "store":
        return app.state.store
    if name == "runner":
        return app.state.runner
    if name == "player":
        return app.state.player
    if name == "root":
        return app.state.data_dir
    if name == "publish":
        return app.state.hub.publish
    if name == "cache":
        if tool_name == "empty_previews":
            return app.state.preview_cache
        return app.state.line_cache
    if name == "preview_cache":
        return app.state.preview_cache
    if name == "line_cache":
        return app.state.line_cache
    if name == "book":
        if tool_name in {"export_audio", "export_status"}:
            return app.state.exports
        return app.state.takes
    if name == "speak":
        if tool_name == "clone_test":
            return speak_reference
        return speak_plain
    return _MISSING


def _dispatch(app: FastAPI, tool: Tool, arguments: dict, speak_chunk, speak_plain, speak_reference, publish_render):
    from mcp.server.mcpserver.exceptions import ToolError

    if tool.name in _GPU:
        app.state.previews.cancel()
        app.state.runner.cancel()
    supplied = dict(arguments or {})
    if tool.name == "export_audio" and "format" in supplied:
        supplied["fmt"] = supplied.pop("format")
    kwargs: dict[str, Any] = {}
    has_keywords = False
    try:
        for name, param in inspect.signature(tool.fn).parameters.items():
            if param.kind is inspect.Parameter.VAR_KEYWORD:
                has_keywords = True
                continue
            if name in supplied:
                kwargs[name] = supplied.pop(name)
            else:
                value = _injected(app, tool.name, name, speak_plain, speak_reference)
                if value is not _MISSING:
                    kwargs[name] = value
        if has_keywords:
            kwargs.update({key: value for key, value in supplied.items() if value is not None})
        if tool.name == "render":
            scene = app.state.store.get_scene(kwargs["scene_id"])
            folder = app.state.data_dir / "renders" / scene["project_id"]
            folder.mkdir(parents=True, exist_ok=True)
            kwargs.update(
                cache=app.state.line_cache,
                speak=speak_chunk,
                dest_wav=folder / f"{scene['id']}.wav",
                dest_timeline=folder / f"{scene['id']}.timeline.json",
                resident=app.state.runner.status().get("engine"),
                publish=publish_render,
            )
        if tool.name == "speak_selection":
            kwargs.update(
                line_cache=app.state.line_cache,
                preview_cache=app.state.preview_cache,
                speak=speak_chunk,
                publish=app.state.hub.publish,
                gate=app.state.previews,
            )
        result = tool.fn(**kwargs)
    except PasteItError as exc:
        raise ToolError(str(exc)) from exc
    if tool.name == "get_studio_state" and isinstance(result, dict):
        result = dict(result)
        result.update(app.state.runner.pill())
        result["player"] = app.state.player.snapshot()
    return result


def _adapter(app: FastAPI, tool: Tool, speak_chunk, speak_plain, speak_reference, publish_render):
    def wrapper(**kwargs):
        return _dispatch(app, tool, kwargs, speak_chunk, speak_plain, speak_reference, publish_render)

    wrapper.__name__ = tool.name
    wrapper.__doc__ = tool.fn.__doc__
    wrapper.__signature__ = _public_signature(tool)
    return wrapper


def _transport_security():
    """Allow the studio host only: loopback, and Tailscale when it is up."""
    from mcp.server.transport_security import TransportSecuritySettings

    from pasteit.net import tailscale_ipv4

    hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", "127.0.0.1", "localhost"]
    origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
    address = tailscale_ipv4()
    if address:
        hosts.extend((f"{address}:*", address))
        origins.append(f"http://{address}:*")
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def mount_mcp(app: FastAPI) -> None:
    """Publish the studio tools on this process at /mcp."""
    from mcp.server.mcpserver import MCPServer
    from mcp_types import ToolAnnotations

    server = MCPServer("PasteIt Studio")

    def speak_chunk(chunk):
        request = getattr(chunk, "request", None)
        extra = request() or None if request else None
        return app.state.runner.speak(chunk.engine, chunk.spoken, voice=chunk.voice, extra=extra)

    def speak_plain(engine, text, voice):
        return app.state.runner.speak(engine, text, voice=voice)

    def speak_reference(engine, text, voice, reference):
        extra = {"reference_wav_path": reference} if reference else None
        return app.state.runner.speak(engine, text, voice=voice, extra=extra)

    def publish_render(event: dict) -> None:
        app.state.render_state = {
            "active": bool(event.get("active")),
            "queue": int(event.get("queue") or 0),
            "line": event.get("line"),
            "scene_id": event.get("scene_id"),
        }
        app.state.hub.publish(event)

    services = (speak_chunk, speak_plain, speak_reference, publish_render)
    for tool in TOOLS:
        hints: dict[str, bool] = {}
        if tool.read_only:
            hints["read_only_hint"] = True
        if tool.destructive:
            hints["destructive_hint"] = True
        server.add_tool(
            _adapter(app, tool, *services),
            name=tool.name,
            description=(tool.fn.__doc__ or tool.name).strip(),
            annotations=ToolAnnotations(**hints) if hints else None,
            structured_output=False,
        )

    def _call(name: str, arguments: dict):
        return _dispatch(app, _BY_NAME[name], arguments, *services)

    @server.resource("pasteit://studio/state", mime_type="application/json")
    def studio_state() -> dict:
        return _call("get_studio_state", {})

    @server.resource("pasteit://project/{project_id}/tree", mime_type="application/json")
    def project_tree(project_id: str) -> dict:
        return _call("list_tree", {"project_id": project_id})

    @server.resource("pasteit://project/{project_id}/roster", mime_type="application/json")
    def project_roster(project_id: str) -> dict:
        return _call("list_roster", {"project_id": project_id})

    @server.resource("pasteit://scene/{scene_id}/script", mime_type="application/json")
    def scene_script(scene_id: str) -> dict:
        return _call("read_scene", {"scene_id": scene_id})

    http_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        transport_security=_transport_security(),
    )
    app.state.mcp = server
    app.state.mcp_session = server.session_manager
    for route in http_app.routes:
        app.router.routes.append(route)
