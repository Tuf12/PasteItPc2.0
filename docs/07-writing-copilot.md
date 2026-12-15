# 07 — Companion (MCP server)

**Status.** Replaces the earlier copilot spec. That spec is withdrawn: no side panel, no four canned buttons, and no model inside PasteIt.

PasteIt does not contain an assistant. It publishes an MCP server. Any desktop agent that speaks MCP (Cursor, Claude Desktop, Claude Code, Codex, or any local client) can connect and fully operate the studio. The agent brings its own model, its own keys, and its own access to the rest of the PC. PasteIt stores none of that.

A model baked into PasteIt is a later experiment. It is not this version.

## How it connects

The MCP server runs inside the same FastAPI studio process on this PC (`mcp` 2.3.0, Streamable HTTP transport mounted at `/mcp` on port 8000). It binds to `127.0.0.1` and the Tailscale interface, matching the studio itself, so both local desktop agents and tailnet-connected agents (such as EidosBot) can reach it without exposing the port to the public internet. For MCP clients that only launch local `stdio` commands, a thin `pasteit-mcp` stdio entrypoint proxies to that same running studio process.

Because the browser studio and the MCP server share one process and one SQLite/file store, every tool call acts on the live project, the live chunk cache, and the same single-GPU speech seat.

- **Live UI sync.** Mutations from MCP push events over the studio WebSocket/SSE channel so the open browser tab updates its project tree, editor buffer, roster cards, cache gutter marks, and player state immediately without a refresh.
- **Undo, revisions, and diff review.** Every AI edit (`write_scene` / `replace_range`) saves a snapshot in the scene's revision history and pushes onto the CodeMirror undo stack. `read_scene` returns a `revision` token so the server detects if the user typed over that section in the meantime. In the editor, AI edits show an inline diff with **Keep** / **Revert** (plus `Ctrl+Z` and `revert_scene` tool support), so you can inspect ranged edits and roll them back cleanly.
- **Tool annotations.** Read-only tools are marked `readOnlyHint: true` and destructive tools (`delete_project`, `delete_chapter`, `delete_scene`, `delete_character`, `delete_unused_lines`, `clear_project_lines`) are marked `destructiveHint: true` so desktop agents can auto-approve safe reads and confirm deletions according to the user's client settings.

## Long-running jobs

MCP clients (like Cursor, Claude Desktop, or agent frameworks) typically enforce a 30–60 second timeout on any single tool call so an unresponsive tool cannot freeze the chat. Rendering a full chapter or exporting an `.m4b` can easily take longer than that on the GPU.

To avoid client-side timeouts (nothing on PasteIt's side cuts the job off):

- `render` and `export_audio` start the background job and return a `job_id` immediately (and emit MCP `notifications/progress` updates while running).
- The agent checks progress with `speech_status` / `export_status` and can cancel with `cancel_speech`.

## Tools

All studio capabilities are exposed as MCP tools so any client works even if it does not support MCP Resources or Prompts.

**Studio state & navigation**

| Tool | What it does |
| --- | --- |
| `get_studio_state` | Returns the open project, chapter, scene, cursor/selection, active mode (`write` / `cast` / `listen`), player state, and GPU seat status |
| `focus_scene` | Switches the open studio view to a given project, chapter, or scene |

**Project & tree**

| Tool | What it does |
| --- | --- |
| `list_projects` | Lists all projects on this machine |
| `open_project` | Opens a project as the active one |
| `create_project` | Creates a new project (title, optional author, default engine) |
| `update_project` | Updates project title, author, cover art path, default engine, or default speaker gap timings |
| `delete_project` | Deletes a project (destructive) |
| `list_tree` | Lists chapters and scenes in explicit order, with durations and cache summary |
| `create_chapter` | Adds a chapter at a given position |
| `create_scene` | Adds a scene inside a chapter |
| `rename_node` | Renames a project, chapter, or scene |
| `move_scene` | Moves a scene to another chapter or position without re-speaking it |
| `reorder_chapters` | Reorders chapters in the project |
| `delete_chapter` | Deletes a chapter and its scenes (destructive) |
| `delete_scene` | Deletes a scene (destructive) |

**Pages & script**

| Tool | What it does |
| --- | --- |
| `read_scene` | Returns the draft with line numbers, `revision` token, parsed speaker turns, per-line cache status (`cached` / `stale` / `generating`), and scene duration |
| `write_scene` | Replaces the scene draft (requires `revision` or `force`) |
| `replace_range` | Replaces a line/character span in the draft, leaving the rest intact |
| `revert_scene` | Reverts the scene to a prior revision snapshot (undoing one or more AI edits) |
| `search_project` | Searches text or speaker turns across all scenes in the active project |
| `import_file` | Imports a `.txt`, `.md`, or `.fountain` file into a new or existing scene |

The parser still does not invent speakers. To tag a tangled prose passage, the agent writes `[Name]:` lines with `write_scene` or `replace_range`. See [02-multi-speaker.md](02-multi-speaker.md).

**Cast & lexicon**

| Tool | What it does |
| --- | --- |
| `list_roster` | Lists every character card, engine, voice, reference WAV, color, and delivery instructions |
| `create_character` | Creates a character card |
| `update_character` | Renames a character across the project, or updates color, engine, or delivery instructions |
| `delete_character` | Removes an unused character card (destructive) |
| `merge_characters` | Merges duplicate names (e.g. `SARAH` and `Sarah`) across the roster and project scenes |
| `assign_voice` | Assigns a catalog voice or saved clone onto a character card |
| `get_lexicon` | Returns the project pronunciation table |
| `set_lexicon` | Adds, updates, or removes a pronunciation row |

**Cloning station & Voice studio**

Exposes the workflow in [05-cloning-station.md](05-cloning-station.md) and voice playground as tools:

| Tool | What it does |
| --- | --- |
| `list_catalog_voices` | Lists available Kokoro, Chatterbox, and Vox presets |
| `list_cloned_voices` | Lists all saved cloned voices with reference paths, durations, and audio URLs |
| `audition_voice` | Synthesizes speech with any engine and voice on custom text; plays through the studio dock player |
| `play_clip` | Plays any audio URL through the studio dock player |
| `play_take_audio` | Plays the source, shaped preview, or clone test audio of a working take in the studio |
| `create_take_from_file` | Loads a WAV or MP3 as the working take (can be standalone or for a character) |
| `create_take_from_catalog` | Speaks a custom phrase or standard test line with a catalog voice as the working take |
| `trim_take` | Sets the kept start/end region (enforces 5–15 s) or cuts head/tail silence |
| `set_take_pitch` | Sets pitch shift (−6 to +6 semitones) |
| `set_take_formant` | Toggles formant preservation (natural voice vs throat size scale) |
| `set_take_pace` | Sets pace (`atempo`) |
| `set_take_bass` | Sets warmth / chest resonance EQ (−10 to +10 dB at 180 Hz) |
| `set_take_treble` | Sets clarity / air presence EQ (−10 to +10 dB at 3.5 kHz) |
| `set_take_quiver` | Sets age tremble / flutter vibrato (0.0 to 1.0) |
| `set_take_space` | Sets space or special effect preset (`dry`, `hallway`, `cave`, `open air`, `telephone`, `radio`, `inner thought`, `cathedral`, `megaphone`, `robot`, `submerged`, `next door`) |
| `preview_take` | Plays the ffmpeg-filtered take (no GPU required) |
| `clone_test` | Runs Chatterbox or Vox on the test sentence using the filtered take as reference |
| `save_voice` | Saves the filtered take (48 kHz mono, −20 LUFS) to the voice library and/or onto a character card |
| `discard_take` | Discards the temporary working take |
| `get_take` | Returns metadata, parameters, and audio URLs for a take |
| `get_take_status` | Checks status of an asynchronous catalog or clone job |
| `delete_cloned_voice` | Deletes a saved cloned voice from the library (destructive) |
| `open_cloning_station` | Triggers the Cloning Station to open in the active browser studio via live SSE sync |
| `close_cloning_station` | Closes the Cloning Station in the browser studio |
| `set_studio_mode` | Switches the active browser studio mode (`write`, `cast`, `voices`, `listen`) |

Microphone recording stays in the studio UI's Cloning Station; the MCP server does not open or control the microphone.

**Speech & cache**

| Tool | What it does |
| --- | --- |
| `speak_selection` | Speaks a text span or line range immediately without writing the scene render |
| `render` | Queues a scene or chapter render (reusing cached lines; returns `job_id`) |
| `speech_status` | Returns which model holds the GPU seat, queue depth, and active `job_id` progress |
| `cancel_speech` | Cancels the current or queued speech job |
| `empty_previews` | Deletes Speak previews and unsaved cloning takes. Saved voices and scene audio stay |
| `delete_unused_lines` | Deletes line WAVs this project no longer uses |
| `clear_project_lines` | Deletes this project’s line cache so the next render speaks those lines again (destructive) |

**Listen, player & export**

| Tool | What it does |
| --- | --- |
| `get_player_state` | Returns playing/paused state, current position, active scene/chapter, and playback speed |
| `player_control` | Play, pause, seek to timestamp or line number, or set playback speed (`0.8`, `1.0`, `1.25`, `1.5`) |
| `get_ambient_bed` | Returns the scene's ambient bed file, level, and ducking settings |
| `set_ambient_bed` | Attaches or clears a bed file on a scene and sets bed level, duck dB, and release ms |
| `export_audio` | Starts an MP3 or chaptered `.m4b` export for a scene, chapter, or full project (ambient bed off by default; returns `job_id` and output path) |
| `export_status` | Checks progress and output path of an export job |

## Optional MCP Resources

For clients that attach MCP Resources directly as context, the server can also mirror read-only views:

- `pasteit://studio/state`
- `pasteit://project/{id}/tree`
- `pasteit://project/{id}/roster`
- `pasteit://scene/{id}/script`

These mirror the read tools above and are never required to operate the studio.

## What stays out

- A chat panel or prompt bar inside the studio.
- A model, a model key, or a model vendor inside PasteIt.
- A fine-tuned model shipped inside the app.
- General PC, shell, or unrelated filesystem tools. The desktop agent already has those.
- Microphone recording via MCP (recording stays a manual action in the Cloning Station UI).

## Libraries

Python `mcp` SDK **2.3.0** (checked 13 December 2026), mounted in the studio's FastAPI process.
