# Implement plan findings

Plan: docs/13-build-plan.md
Started: 2026-12-13 06:30 (UTC-6)

## Plan purpose

Turn PasteIt into a browser-based writing studio (PasteIt 2.0) in small phases: start with a local server and empty desk/phone shells, then add projects and SQLite, the script editor, one-at-a-time GPU speech, scene rendering, playback, speak-selection previews, voice cloning, audiobook export, and finally MCP tools for a desktop writing agent. Behavior comes from specs `00`–`12`; the build plan is only the order of work. The old Tk app and live library stay untouched until a deliberate import.

## Quick summary

- Phase 1: Yes
- Phase 2: Yes
- Phase 3: Yes
- Phase 4: Yes
- Phase 5: Yes
- Phase 6: Partial — dock/editor miss fresh audio/timeline after render until scene is re-opened
- Phase 7: Partial — loop ignores cue-only edits; Stop is client-only
- Phase 8: Yes
- Phase 9: Yes
- Phase 10: Yes

## Phase 1 — Scaffold

**This phase was supposed to:**
- Add a Python 3.12 `pasteit` package here with FastAPI, uvicorn, and pydantic at the versions in `libraries.md`, plus the React/Vite/Tailwind UI stack (no CodeMirror or wavesurfer yet, and the API must not import torch).
- Make the `pasteit` command start uvicorn, open the studio in its own browser window with the PasteIt icon (separate from the everyday browser), and stop the server (and any speech children) when you quit the command. The PasteIt icon runs that same entry point. The phone home screen uses the same icon. No Tk, tray, or accounts.
- Listen on loopback and Tailscale only, port 8000, serving the built studio from the same process; use Vite’s dev server with an API proxy during development.
- Ship one React app with two layouts: desktop (tree left, empty center, Cast panel closed by default on the right) and mobile (bottom nav, full-width center, tree in a drawer, empty Cast).
- Let Write, Cast, and Listen change the center while keeping scene title (“Untitled scene”), model pill (no model, nothing waiting), and a non-playing player dock (play/pause, ±5s, `m:ss` time, 1.0× speed).
- Create `~/.local/share/pasteit-studio` on first run with empty `cache/lines/` and `cache/previews/` (not the live PasteIt library).
- Copy unit tests that do not boot the server or speech stack (parser, roster, text, cache keys, timeline, plus scaffold/bind/data-dir checks).

**Fully completed?** Yes

**Left out:**
- Nothing required for this phase. SQLite, editor, WebSocket, real tree, speech, and a playing dock are intentionally later phases, as the plan says.

**To finish it:**
- Nothing code-wise for phase completion. For day-to-day use you may still want to install the desktop file or point a shortcut at your venv’s `pasteit` if you rely on the launcher.

**You verify later:**
- Run `pasteit` (or the PasteIt icon): its own window opens, desktop layout at wide width, mobile layout below ~768px.
- Title, model pill, and dock stay visible when switching Write, Cast, and Listen on both layouts.
- Quitting the terminal command stops the server; closing the tab does not.
- Optional: run the unit test suite once (no server/GPU) to confirm copied tests still pass.
- Confirm Tailscale URL works when Tailscale is up (code binds both addresses; this machine’s IP was not checked here).

## Phase 2 — Project store

**This phase was supposed to:**
- Add SQLite in `~/.local/share/pasteit-studio` (`studio.sqlite`) with explicit ordering for projects, chapters, and scenes—not alphabetical sorting.
- Model rows for project (title, author, cover path, default engine, same-speaker and speaker-change gaps with 160 ms / 450 ms defaults), chapter (title, position), scene (draft, position, chapter link, rendered audio and timeline paths, ambient bed path and duck settings), project-scoped characters (name, color, engine, voice, reference WAV, delivery instructions; no per-line pitch), lexicon (whole-word, case-insensitive respellings), and scene revisions (snapshot + revision token for later editor races).
- Import `.txt`, `.md`, or `.fountain` as one project, one chapter, and one scene; support a one-time read-only copy from the old flat PasteIt library into the new store without touching `~/.local/share/pasteit`.
- Expose create, rename, reorder, and move for scenes (and chapters) through the HTTP API, with import text round-tripping; moving a scene must not change audio paths.
- Wire companion-shaped tool functions (`list_projects`, `open_project`, `create_project`, `update_project`, `delete_project`, `list_tree`, `create_chapter`, `create_scene`, `rename_node`, `move_scene`, `reorder_chapters`, `delete_chapter`, `delete_scene`, `import_file`, `focus_scene`, partial `get_studio_state`) with `destructiveHint` on destructive tools; HTTP `/mcp` may stay a stub.

**Fully completed?** Yes

**Left out:**
- CodeMirror editor and live manuscript editing in the browser (phase 2).
- Streamable HTTP MCP mount at `/mcp` (stub only, as the plan allows).
- The desk/phone UI still shows an empty tree placeholder; tree CRUD is API- and store-tested, not wired in React yet.
- Roster/lexicon companion tools and HTTP routes for manual cast edits (`read_scene`, `get_lexicon`, etc.) belong to later phases; lexicon writes exist on the store for tests and import, not on general REST yet.

**To finish it:**
- Nothing required for this phase’s **Done when** line. Hook the UI tree and WebSocket sync when you build the write shell.

**You verify later:**
- Via API or tools: create a project and scenes, rename and reorder chapters, move a scene between chapters and within order; confirm `rendered_audio_path` / `timeline_path` unchanged after move.
- Import a `.fountain` or `.md` file and confirm `GET` scene returns the same draft text; re-import into an existing scene bumps revision and revision history.
- Run `POST /api/import/library` against a copy of an old library and confirm source folders are unchanged and characters import without pitch fields.
- Optional: run `tests/test_store.py` once (no server port bind in those tests beyond in-process ASGI).

## Phase 3 — Write shell

**This phase was supposed to:**
- Wire the phase-0 desk and phone shells to real manuscript work: desktop tree left, CodeMirror 6 center, Cast panel still empty until opened; mobile full-width editor, bottom nav, tree in a drawer.
- Add CodeMirror packages from `libraries.md` (no Fountain package in the browser).
- Send draft text to the Python parser and paint speaker colors in the gutter from the roster; scene headings and `CUT TO:` (and similar transitions) must not get a “will be read” speaker color.
- On save, persist a scene revision; companion/agent writes use the same store path, with revision races returning conflict instead of overwriting.
- Push live updates over WebSocket or SSE so store changes from outside the tab refresh the tree and editor without a full page reload.
- Keep the model pill and player dock visible but non-functional (no GPU).
- Ship companion-shaped tools: `read_scene` (with revision), `write_scene`, `replace_range`, `revert_scene`, `search_project`; optional small inline Keep/Revert diff chrome can wait for the companion pass if undo and `revert_scene` work.

**Fully completed?** Yes

**Left out:**
- Inline Keep/Revert diff UI for agent edits (plan allows deferring to phase 9; conflict banner and `revert_scene` exist server-side).
- Streamable HTTP MCP at `/mcp` (still a stub, as in phase 1).
- In-browser project search UI (search is API/MCP only).
- Tree UI has no rename for chapters/scenes (rename is on `POST /api/rename` / `rename_node` only).
- External writes pushed over SSE replace the buffer when you are not typing; they do not add a CodeMirror undo step (agent loop polish is phase 9).

**To finish it:**
- Nothing required for this phase’s **Done when** line. Add inline diff chrome in the companion pass if you want agent edits to feel first-class before phase 9.

**You verify later:**
- Desk and phone: create/open a project, pick a scene, type a short script; gutter shows different colors for two speakers (e.g. Sarah vs Narrator) and no color strip on `INT.` lines or `CUT TO:`.
- Ctrl+Z undoes typing; debounced save updates revision without losing local undo.
- Drag chapters and scenes in the tree to reorder or move scenes; another tab or MCP `write_scene` should update tree/buffer via `/api/events` when you are not mid-edit.
- Stale revision: if something else saves first, the editor shows the conflict hint and does not overwrite the server draft.
- Optional: run `tests/test_drafts.py` once (no server/GPU) for classify, paint, revision conflict, replace, revert, and search.

## Phase 4 — GPU seat

**This phase was supposed to:**
- Add `runner.py` as the supervisor so the API process never imports torch; keep the three existing TTS server scripts as backends on `POST /v1/audio/speech`.
- Run Kokoro from `~/.venvs/optimalx-voice/bin/python` with Kokoro on CUDA (no CPU hide); use the existing VoxCPM2 and Chatterbox virtualenvs on ports 8091 and 8093 with `load_denoiser=False` for Vox.
- Enforce one exclusive GPU seat: loading an engine stops the holder, waits for the process to exit and VRAM to recover, checks free RAM/VRAM before loading weights, then starts the requested server.
- Apply the same guards on all three: 70% PyTorch VRAM fraction, refuse load under 6 GB free RAM, refuse speak under 3 GB free RAM or 1.5 GB free VRAM, one in-process job at a time, 180 s deadline then exit.
- Unload after 10 minutes idle (process exit; weights stay in the Hugging Face cache); active speak jobs and queued requests keep the model loaded.
- Show Kokoro, Vox, Chatterbox, or none on the model pill, plus queue depth and “switching to …” during swaps.
- Add companion-shaped tools `speech_status`, `cancel_speech`, and `list_catalog_voices` (not a full scene stitch).

**Fully completed?** Yes

**Left out:**
- In-browser control to speak a test line; the pill updates from the API/SSE when the runner changes state (`POST /api/speech/line` is the dev path).
- Streamable HTTP MCP at `/mcp` is still a stub; speech tools exist as Python functions and HTTP routes under `/api/speech/*`, same pattern as earlier phases.
- Vox and Chatterbox Python paths point at `../PasteItpc/.venv-voxcpm` and `../PasteItpc/.venv-chatterbox`; Kokoro expects `~/.venvs/optimalx-voice` on this machine.
- Full scene render and stitch (explicitly the next phase).

**To finish it:**
- Nothing required in code for this phase’s build list. On your machine, confirm those three virtualenvs exist (or adjust paths) before you run the GPU sits.

**You verify later:**
- In one sitting: `POST /api/speech/line` (or equivalent) with Kokoro and a short line; audio returns and the pill shows Kokoro.
- In a later sitting: one Vox line; watch the pill show the swap to Vox.
- In another later sitting: one Chatterbox line.
- Once: leave the seat idle 10 minutes with no speech requests and confirm the speech process exited.
- Do not chain Kokoro, Vox, Chatterbox, and idle in a single session (per the plan).
- Optional: run `tests/test_runner.py` once (mocked processes; no real GPU).

## Phase 5 — Hear a scene

**This phase was supposed to:**
- Port parsing, roster matching, line chunking, and the line cache; stitch scenes at a fixed 48 kHz with silence gaps between turns.
- Parse scenes so untagged prose is Narrator, headings and transitions stay silent, and parentheticals are delivery notes—not spoken words.
- Apply the pronunciation lexicon to spoken text only (manuscript spelling unchanged; Chatterbox tags not rewritten).
- Cache each line chunk by spoken text, engine, model, voice, instructions/tags, and reference file path/size/mtime—not gaps or playback speed; keep stored WAVs at each engine’s native rate.
- Speak uncached chunks in engine groups (finish one engine, swap once, next engine) while joining in script order; skip the GPU for cache hits.
- Split long turns near 500 characters for Kokoro/Vox and 1200 for Chatterbox, using the 160 ms same-speaker gap inside a split.
- Resample every turn to 48 kHz mono 16-bit, insert 0 ms / same-speaker / speaker-change gaps, write scene WAV plus sentence timeline together, and leave `cache/lines/` untouched if stitch fails.
- Show gutter marks: filled (cached), hollow (would synthesize), pulsing (line on GPU); pill “waiting” count is hollow lines in the active render job.
- Route Vox emotion as instructions, Chatterbox only in-line tags, ignore delivery notes on Kokoro.
- Expose `render` (immediate `job_id`, progress events), roster and lexicon companion tools, and API routes; roster can stay API-only until Cast cards ship.
- Allow raw `<audio>` playback of the scene file (full dock is later).

**Fully completed?** Yes

**Left out:**
- Cast character cards in the browser (still an empty list; roster CRUD is on REST/MCP as the plan allows until phase 7).
- A dock that plays or scrubs (controls stay disabled; a separate `<audio controls>` bar appears after render, per plan).
- Listen-mode line highlighting during playback, chapter scrub marks, and Speak selection (later phases).
- Streamable HTTP MCP at `/mcp` (still a stub; tools and HTTP routes match earlier phases).

**To finish it:**
- Nothing required for this phase’s **Build** list in code. Assign engines/voices for named speakers via API if you want a non-default voice before the first render.

**You verify later:**
- Write a short scene with Narrator prose and one tagged speaker (e.g. Sarah); click **Render** on desk or phone.
- Listen once via the scene `<audio>` bar; confirm a 48 kHz scene WAV and timeline exist on disk.
- Edit a single line and render again: gutter should show only that line hollow/pulsing briefly, pill queue should count just missing lines, and total GPU time should feel like one line—not a full re-read.
- Optional: `POST` roster/lexicon changes, then render; optional once: run `tests/test_render.py` (no GPU/server).

## Phase 6 — Player and follow-along

**This phase was supposed to:**
- Replace ffplay with a single HTML5 `<audio>` player in the dock: play/pause, ±5s skip, scrub on release, `m:ss` time, speed 0.8–1.5× via `playbackRate` only, volume and mute in the browser, and a scene-loop toggle (not Speak loop).
- Show line marks from the sentence timeline; clicking a mark, Alt-clicking a script line, or long-pressing a line on phone seeks playback to that line.
- Highlight the active spoken line in the speaker’s color in Listen; Write may show the same highlight and must not move the caret while you type.
- Keep the viewport still during typing and reading unless **Follow the line** is on (default off); when on, scroll with the spoken line; support a one-shot jump to the current line without turning follow on.
- Set Media Session metadata (project title, scene name, artist “PasteIt Studio”) and handlers for play, pause, seek ±5s, and previous/next scene (chapter-level prev/next wait for phase 8).
- Keep one sound at a time; show the dock on Write, Cast, and Listen.
- Expose companion-shaped `get_player_state` and `player_control` (server state + SSE to the tab).

**Fully completed?** Partial

**Left out:**
- After a render finishes, live updates refresh `studio` and `incoming` but not the main `script` object the dock and editor read for `audio_url` and `timeline`, so playback and line marks may stay disabled or stale until you re-focus the scene or reload (workaround: pick the scene again in the tree).
- Streamable HTTP MCP at `/mcp` is still a stub (tools and REST routes match earlier phases).
- `player_control` seeks by timestamp, not by line number (line seek is in the UI only).
- Follow is a toggle plus a separate **Jump** button, not one control where clicking while off jumps once (behavior is reachable either way).

**To finish it:**
- When render completes or `GET /api/studio` gains an `audio_url` for the open scene, merge timeline/audio into `script` (or wire `Dock` / `ScriptEditor` to `studio` + fresh `/script` payload) so the dock enables without re-opening the scene.

**You verify later:**
- Render a scene, then play from the dock without re-opening the scene; confirm audio loads and scrub marks appear.
- Jump to a line from a scrub-bar mark and from the script (Alt-click on desk; long-press on phone).
- Type during playback: page should not scroll on its own; turn **Follow the line** on and confirm it scrolls with the spoken line; use **Jump** for a one-shot scroll.
- Scene loop toggles repeat on the scene file; speed changes pitch via browser rate only.
- Lock-screen play/pause on phone works for that scene (Media Session).
- Optional: `GET /api/player`, `POST /api/player/control`, or MCP `player_control` from a companion; optional once: `tests/test_player.py` (no server/audio).

## Phase 7 — Speak selection

**This phase was supposed to:**
- Offer **Speak** and **Loop** on a text selection via a floating pill; desktop right-click and phone long-press (with a selection) open the same actions. Long-press with no selection still seeks (player behavior).
- Plan the highlight with the same parser as a render: an explicit cue uses that card; prose without a cue uses the speaker of the line above, or Narrator.
- Apply the pronunciation lexicon the same way as a full render.
- If the planned audio already lives in the line cache, play that file and skip the GPU; otherwise synthesize into `cache/previews/` only—never into `cache/lines/` or the scene render paths.
- Support Speak loop vs scene loop separately: loop replays the preview; after typing stops for 400 ms, re-synthesize when the highlight or assigned card changes, and swap audio on the next loop repeat (no GPU call per keystroke).
- Stitch multi-turn selections with the same gaps and 48 kHz join as scenes, still stored only as previews.
- When a scene **Render** starts, cancel in-flight preview work that has not begun a sentence; cancelling Speak drops queued runner work but does not abort a GPU call already speaking a sentence.
- On a cold engine, swap models immediately with the model pill and Speak pill showing “switching to …”; pause scene playback for the preview and resume afterward if it was playing.
- Ship companion-shaped `speak_selection` and `empty_previews` plus HTTP routes (`POST …/speak`, `POST /api/previews/empty`, preview audio URLs).

**Fully completed?** Partial

**Left out:**
- Loop mode re-triggers synthesis only when the **selected text** changes after 400 ms; editing the speaker cue or cast assignment above the same highlight does not force a new take (plan asked for highlight **or card** changes).
- **Stop** on the pill restores scene audio in the dock but does not call preview gate cancel or `cancel_speech`; a preview job already on the GPU may still finish and push a `preview` event that can play again.
- Streamable HTTP MCP at `/mcp` is still a stub (tools and REST match earlier phases).

**To finish it:**
- In loop mode, compare a stable fingerprint of the planned chunk(s)—e.g. speaker, engine/voice/key from `/api/parse` or a lightweight plan endpoint—not only the selection string, before calling speak again.
- Wire **Stop** to `previews.cancel()` and/or `POST /api/speech/cancel` so queued and not-yet-started preview work is dropped without killing an in-flight sentence.

**You verify later:**
- Highlight a sentence, **Speak**, then **Loop**; change a word, pause typing, and confirm the next loop plays the updated preview (no new scene WAV).
- Multi-line selection with two speakers: one stitched preview URL under `/api/audio/previews/`, nothing new under `cache/lines/` or the scene render folder.
- Re-highlight text that already rendered: playback should come from `/api/audio/lines/` with `spoken: 0` in the preview event.
- Start **Render**, then **Speak** (or the reverse): only one GPU job at a time; mid-sentence speech should finish, not be killed.
- Cold swap (e.g. Vox line after Kokoro idle): pills show switching; scene dock pauses and resumes after the preview.
- Phone: long-press with selection opens the pill; long-press without selection seeks.
- Optional once: `tests/test_preview.py` (no GPU/server).

## Phase 8 — Cast and the cloning station

**This phase was supposed to:**
- Make Cast the roster: each card shows name, color, and voice (catalog or saved clone). Pitch and effect sliders stay off the card; pronunciation opens from Cast.
- From **New voice**, open a full-screen cloning station: get a take via browser microphone (`MediaRecorder`), file drop (WAV/MP3), or a catalog test line (Kokoro OK; recording not via MCP).
- On desk, trim with wavesurfer.js and Regions (5–15 s enforced; shorter/longer refused; optional cut head/tail silence). Playback before save uses the trimmed region through the ffmpeg filter path.
- Adjust pitch (−6…+6, rubberband with preserved formant), pace (0.8…1.3), and one space preset (dry, hallway, cave, open air, telephone, radio, inner thought) without touching the GPU; level with loudnorm then alimiter; output 48 kHz mono.
- Run a clone test on Chatterbox or Vox with the fixed sentence and the filtered take as reference; save disabled until the test has played; discard drops the working take.
- **Save** writes `voices/clones/<project>/<character>.wav`, updates the card’s reference and engine to the engine that passed the test; replacing the file changes size/mtime so only that character’s line cache keys change.
- Assign a catalog voice on the card to skip the station; phone opens the station with record/drop enough, trim and sliders desk-only.
- Expose companion-shaped take tools: `create_take_from_file`, `create_take_from_catalog`, `trim_take`, `set_take_pitch`, `set_take_pace`, `set_take_space`, `preview_take`, `clone_test`, `save_voice`, `discard_take` (no microphone tool), plus matching HTTP routes.

**Fully completed?** Yes

**Left out:**
- Nothing required for this phase’s build list. The streamable HTTP MCP mount is still a later companion pass, as in earlier phases.
- There is no microphone MCP tool (by design).

**To finish it:**
- Nothing code-wise for this phase’s **Done when** line.

**You verify later:**
- Save a clone end-to-end: card shows “Saved clone” and the engine from the test; clone WAV lives under `voices/clones/`.
- Edit the script and render again: only that character’s lines should go hollow/re-speak; other speakers should stay cached (cache keys include reference path, size, and mtime).
- On desk, move pitch/pace/space and watch the model pill: no GPU load until **Clone test** (catalog **Speak** and the test itself will load a model).
- Phone: open **New voice**, record or drop a 5–15 s take; confirm trim/sliders are not shown and clone test/save still work.
- Optional once: `tests/test_takes.py` (ffmpeg mocks; no server/GPU).

## Phase 9 — Bed, chapter playback, export

**This phase was supposed to:**
- Let you attach one ambient bed file per scene (WAV or MP3 you supply; no built-in library). The bed loops to the scene length, lives on disk with duck settings on the scene row, and never enters the line cache.
- Mix speech plus looping bed in the browser for studio audition: default about 6 dB duck during speech with ~200 ms release back up; changing the bed or duck settings re-mixes only, no re-speak.
- Export mixes with ffmpeg `sidechaincompress` and `alimiter` on the sum when you opt in; export from Listen with scope scene, chapter, or whole project; MP3 or M4B; ambient bed off by default; async `job_id` and download when done—no GPU, no re-speaking cached lines, no upload.
- MP3 via `libmp3lame -q:a 2` with ID3 title/author/chapter naming for chapter scope; no chapter cues inside MP3.
- M4B at 48 kHz, AAC mono 96 kbps (no bed) or stereo 128 kbps (stereo bed), chapter markers from summed scene durations (project chapters, not one marker per scene unless you structured it that way), project cover, `.m4b` extension.
- Scrub bar chapter marks when playing an assembled chapter or book; Media Session previous/next steps by chapter in that mode and by scene when playing a single scene.
- Three separate cache actions: empty previews, delete unused line audio for the project, re-speak project (clear line cache only).
- Companion-shaped tools and HTTP routes: `get_ambient_bed`, `set_ambient_bed`, `export_audio`, `export_status`, `delete_unused_lines`, `clear_project_lines`, plus playback assembly for chapter/book listen.

**Fully completed?** Yes

**Left out:**
- Nothing required for this phase’s build list. Streamable HTTP MCP mount, stdio proxy, and Keep/Revert diff chrome belong to the next companion pass, not here.
- Browser ducking follows timeline segment edges; exported files use ffmpeg sidechain—the plan says the file wins if they disagree; there is no automatic “sync preview to file” step in code.
- Companion `get_ambient_bed` advertises a JSON bed URL, not the streaming audio path the dock uses (`/api/scenes/…/bed/audio`).

**To finish it:**
- Nothing code-wise for this phase’s **Done when** line.

**You verify later:**
- Two-chapter project: **Export** M4B, open the file in a player you use; chapter skip lands on the right place, cover art shows, file plays.
- Attach a rain (or similar) bed; hear ducking in the dock on a rendered scene; export with **Include bed** checked and confirm ducking in the file; confirm `cache/lines/` unchanged after bed attach and export.
- **Play book** / **Play chapter**: chapter ticks on the scrub bar; lock-screen or headset previous/next moves by chapter (or loads the neighboring chapter), vs scene stepping when only one scene is loaded.
- Optional once: `tests/test_export.py` (ffmpeg/ffprobe; no server/GPU).

## Phase 10 — Companion pass

**This phase was supposed to:**
- Mount the real MCP server (`mcp` 2.3.0, Streamable HTTP at `/mcp`) inside the same FastAPI studio process, on the same loopback/Tailscale bind as the REST API.
- Ship a thin `pasteit-mcp` stdio entry point that proxies to the already-running studio (clients that only launch local commands do not start a second server).
- Expose optional MCP resources mirroring read tools: `pasteit://studio/state`, `pasteit://project/{id}/tree`, `pasteit://project/{id}/roster`, `pasteit://scene/{id}/script`.
- Mark read-only tools with `readOnlyHint` and destructive tools with `destructiveHint` so agents can treat reads and deletes appropriately.
- Rely on `write_scene` / `replace_range` with revision tokens for agent edits; finish the Keep / Revert diff UI if the write shell shipped it thin.
- Support a full desktop-agent writing loop (retag prose, render changed lines, listen) while the open browser tab stays in sync via SSE/WebSocket—no in-app chat panel.

**Fully completed?** Yes

**Left out:**
- Nothing required by this phase’s **Build** list. Long jobs still report progress through the studio SSE channel and status tools (`speech_status`, `export_status`); there is no separate MCP `notifications/progress` stream in code (spec `07` mentions it as an option for chat clients—polling the status tools is enough for the plan).
- The agent-edit review is a short diff banner under the editor, not highlighted diff inside the CodeMirror buffer (matches “finish” the thin chrome from phase 2).

**To finish it:**
- Nothing code-wise for this phase’s **Done when** line.

**You verify later:**
- Start `pasteit`, then connect a desktop MCP client to `http://127.0.0.1:8000/mcp` or run `pasteit-mcp` (stdio) with the studio already up; confirm the full tool list matches `TOOLS` in `pasteit/mcp_server.py`.
- Walk one real chapter once: agent retags a prose passage into `[Name]:` lines with `write_scene` or `replace_range`, you **Keep** or **Revert** in the tab, call `render`, listen—tree, buffer, gutter, and player should update without a full page reload (if the dock stays stale after render, re-focus the scene—see Phase 6 note).
- Confirm destructive tools show `destructiveHint` and read-only list/tree/scene tools show `readOnlyHint` in your client.
- Optional once: `tests/test_mcp.py` (in-process MCP round-trip; no port bind beyond ASGI).