# 13 — Build plan

The specs in `00` through `12` are the behavior. This doc is the order we build it. Spec numbers are not phase numbers. A scene you can hear is the end of phase 4. Cloning, the ambient bed, and the audiobook file come after that, because each of them needs a scene that already stitches.

Nothing in this repo is built yet. The running app is `PasteItpc`, next to this folder. We lift the pieces that already match a spec and leave the Tk window behind.

## Decisions this plan uses

- Browser studio only (one React codebase with two dedicated layout shells: desktop and mobile). The start command serves the API and the page on port 8000 and opens PasteIt in its own browser window, with the PasteIt icon, separate from the browser used for the internet. The phone home screen uses that same icon. No Tk window and no tray.
- Bind to this machine and the Tailscale interface. Do not listen on every interface, and do not publish the port.
- New data directory while we build: `~/.local/share/pasteit-studio`. The live `PasteItpc` library stays where it is until a one-time import is proven against a copy.
- Kokoro, VoxCPM2, and Chatterbox share one GPU seat. Kokoro is `KPipeline(..., device="cuda")` from `~/.venvs/optimalx-voice`. PasteIt does not upgrade that environment. Idle unload is 10 minutes.
- The Python parser is the only parser. The editor colors speakers from a parse result. It does not re-implement Fountain in JavaScript.
- Pronunciation is a respelling table, not IPA. Pitch, pace, and space are baked into the saved clone, not applied per line.
- Speak-selection previews go to `cache/previews/` and never into `cache/lines/`. A highlight that is already a full rendered turn plays that line file. The review question at the bottom of [03-speak-selection.md](03-speak-selection.md) still says a preview should fill the line cache. The rules in that doc and in [08-chunk-cache.md](08-chunk-cache.md) say the opposite, and this plan follows the rules.
- Follow-along does not move the page on its own, while typing or while reading. A **Follow the line** control is off by default. Turning it on scrolls with the spoken line. A click while it is off jumps once to the spoken line and leaves the control off. This is the review note in [09-follow-along.md](09-follow-along.md).
- The companion is an MCP server in the studio process. Tools show up in the phase that builds the operation they call. There is no chat panel and no model key inside PasteIt.
- One phase at a time. Unit tests that do not start the server or a speech process can run once. Do not boot the app twice in one sitting. A GPU check is one engine, a short line, then stop. A mixed-engine scene is a manual listen, not a loop.

## What we lift, and what we leave

From `PasteItpc`, copy and then change only where a spec says the current behavior is wrong:

| Keep | Leave behind |
| --- | --- |
| `parser.py`, `roster.py`, `textutil.py`, `cache.py`, `timeline.py`, `speech.py`, `voice_catalog.py`, `speech_engines.py`, `errors.py` | `ui.py`, `player.py` (ffplay), `clipboard.py` |
| `tts/kokoro_openai_server.py`, `tts/voxcpm_openai_server.py`, `tts/chatterbox_openai_server.py` | The Tk path in `__main__.py`. Kokoro’s `CUDA_VISIBLE_DEVICES=""` |
| Unit tests for parser, roster, text, cache keys, and timeline math | Any test that starts the server or loads a model |
| The web stack versions already in `PasteItpc/web` (React 19.3.1, Vite 8.4.2, Tailwind 4.3.5) | The current `App.jsx` as the 2.0 shell. It is a reference for the player and the selection pill, not the layout we ship |

`pasteit/service.py` is about a thousand lines and mixes the library, the stitch, and the process supervisor. We do not port it whole. The supervisor becomes `runner.py`. The flat library becomes the SQLite store. The stitch stays in `audio.py` and gains the 48 kHz resample.

## The order

| Phase | You can do this when it is done | Specs |
| --- | --- | --- |
| 0. Scaffold | Start PasteIt, get the desktop or phone shell in the browser, quit and have the server stop | 00 |
| 1. Project store | Create a project, chapter, and scene. Import a file into that shape | 11 |
| 2. Write shell | Write in CodeMirror, see speaker colors, use the tree on the desk and the phone | 00, 02 |
| 3. GPU seat | Speak one short line on Kokoro, and later one on Vox and one on Chatterbox, with a visible swap | 01 |
| 4. Hear a scene | Render a scene, edit one line, re-speak only that line, get a 48 kHz scene file | 02, 08 |
| 5. Player | Scrub, skip, follow a line on purpose, keep the page still while you read | 06, 09 |
| 6. Ear-check | Highlight, Speak, Loop, without writing a scene file | 03 |
| 7. Cast and clone | Save a voice from a take, and have only that character go stale | 04, 05 |
| 8. Book | Duck a bed under the scene, export MP3 and a chaptered `.m4b` | 06, 10, 12 |
| 9. Companion pass | A desktop agent retags a passage, renders the changed lines, and you hear them | 07 |

Phases 5, 6, and 7 all need phase 4. They stay in that order so the player is how you judge a clone, and Speak is how you judge a line before you re-render. We do not build them in parallel.

---

### Phase 0 — Scaffold

**Why now.** Every later phase needs a process that is not `PasteItpc`, a data directory that is not the live library, and the frame from [00-studio-shell.md](00-studio-shell.md).

**Build**

- Python 3.12 package in this repo. FastAPI 0.168.0, uvicorn 0.56.0, pydantic 2.14.4, the Studio UI versions in [libraries.md](libraries.md). The API environment does not import torch. CodeMirror and wavesurfer wait until the screens that use them.
- `pasteit` starts uvicorn, then opens the studio in its own browser window, with the PasteIt icon, separate from the browser used for the internet. The PasteIt icon runs that same command. On a phone, add the Tailscale page to the home screen so it uses the PasteIt icon and opens on its own. Closing the window stops the server and any speech process it started. Quitting the command does the same. No Tk window, no tray, no accounts.
- Listen on `127.0.0.1` and the Tailscale address only. Port 8000. Do not bind every interface, and do not publish the port. The built page is served by that same process. Development proxies to Vite.
- One React codebase, two layout shells. A desk-width window is the multi-column shell: project tree on the left, empty center, Cast on the right and closed until you open it. A phone-width window, including a phone on Tailscale, is the other shell: bottom navigation, full-width center, the tree in a drawer, Cast as an empty list.
- Write, Cast, and Listen switch that center. All three keep the scene title, the model pill, and the player dock on screen. The title is an untitled scene. The pill shows that no model holds the seat and that nothing is waiting, as in [01-model-runner.md](01-model-runner.md). The dock shows play, pause, back 5 seconds, forward 5 seconds, time as `m:ss`, and speed at 1.0×, as in [00-studio-shell.md](00-studio-shell.md). Those controls do not play.
- Data root `~/.local/share/pasteit-studio`, created on first run, with `cache/lines/` and `cache/previews/` reserved and empty. That is the split in [08-chunk-cache.md](08-chunk-cache.md). It is not `~/.local/share/pasteit`.
- Copy the unit tests that do not start a server. They should pass once. Do not start the speech servers in this phase.

**Done when.** The command, or the PasteIt icon, opens the studio in its own window. The desk shows the multi-column shell. A phone-width window shows the mobile shell. Title, pill, and dock stay up in Write, Cast, and Listen. Quitting the command stops the server. The live PasteIt library is untouched.

**Not yet.** SQLite tables, the CodeMirror editor from [00-studio-shell.md](00-studio-shell.md), WebSocket sync, a tree with real chapters, gutter marks, speech, and a dock that plays. Scrub, volume, mute, scene loop, and the bar marks arrive with the player.

---

### Phase 1 — Project store

**Why now.** The cache, the player’s chapter marks, and the `.m4b` all need a project, a chapter, and a scene. Building screens on the flat library means throwing those screens away.

**Build**

SQLite in the new data directory. Explicit order, not alphabetical names.

- Project: title, author, cover image path, default engine, same-speaker gap (default 160 ms), speaker-change gap (default 450 ms).
- Chapter: title, position.
- Scene: draft text, position, chapter, rendered audio path, timeline path, ambient bed path and duck settings (columns can exist before the bed feature writes them).
- Character: project-scoped name (case-insensitive), color, engine, voice id, reference WAV path, delivery instructions. No per-line pitch field.
- Lexicon row: written form, spoken respelling. Whole word, case-insensitive.
- Scene revision: snapshot, revision token. `read_scene` will return the token so a later write can see that the user typed in the meantime. Build the table now so phase 2 does not migrate the editor.

Import of `.txt`, `.md`, or `.fountain` creates one project, one chapter, one scene. A one-time importer can read the old flat library from a path you pass and write into the new directory only. It does not delete or rewrite `~/.local/share/pasteit`.

**Done when.** Through the API you can create, rename, reorder, and move scenes, and an imported file round-trips its text. Moving a scene does not touch audio, because there is no audio yet.

**Companion tools that land here.** `list_projects`, `open_project`, `create_project`, `update_project`, `delete_project`, `list_tree`, `create_chapter`, `create_scene`, `rename_node`, `move_scene`, `reorder_chapters`, `delete_chapter`, `delete_scene`, `import_file`, `focus_scene`, and a partial `get_studio_state`. Destructive tools carry `destructiveHint`. The HTTP MCP mount can be a stub until phase 2 if the store tests are easier without it. The tool functions themselves exist in this phase so the store has one caller shape.

**Not yet.** The editor.

---

### Phase 2 — Write shell

**Why now.** The store is invisible until you can sit in a scene. Speech before the editor means debugging audio with no manuscript.

**Build**

The shells from phase 0, with a manuscript in them. Shared state.

- Desktop: the left column lists the project, CodeMirror 6 is the center, and Cast stays closed on the right until you open it. Mobile: bottom navigation stays, the editor is full width, and the tree is the drawer. Cast can still be an empty list in this phase.
- CodeMirror packages from [libraries.md](libraries.md): `@codemirror/view` 6.44.3 and the state, language, and commands packages it expects. No Fountain package.
- The editor sends the draft to the Python parser and paints speaker colors from the roster. Scene headings and `CUT TO:` are not given a speaker color that implies they will be read.
- Saving the draft writes a revision and pushes the edit onto the editor undo stack. An agent write in a later phase uses the same path.
- WebSocket (or SSE) from the studio process. A store change from outside the tab updates the tree and the buffer without a refresh.
- Model pill and player dock stay on screen and do nothing yet.

**Done when.** You can write a short scene on the desk and on the phone, see Sarah and the Narrator in different gutter colors, reorder the tree, and undo a typed change. No model loads.

**Companion tools.** `read_scene` (with `revision`), `write_scene`, `replace_range`, `revert_scene`, `search_project`. A write that loses the revision race returns a conflict instead of clobbering the draft. Inline Keep / Revert for an agent edit can wait until phase 9 if the undo stack and `revert_scene` already work. Prefer shipping the diff chrome in this phase if it is small. The behavior is specified in [07-writing-copilot.md](07-writing-copilot.md).

**Not yet.** A GPU process.

---

### Phase 3 — GPU seat

**Why now.** This is the piece that can pin the machine. It is proven with one short line before any scene stitch depends on it.

**Build**

`runner.py` is the supervisor. The API process never imports torch. The three existing server scripts stay the backends, each on `POST /v1/audio/speech`.

- Kokoro: same Python (`~/.venvs/optimalx-voice/bin/python`), same `kokoro` 0.9.4, `device="cuda"`. Remove the CPU hide. Do not `pip install` into that environment.
- Vox: existing virtualenv, `voxcpm` 2.0.3, `load_denoiser=False`, port 8091.
- Chatterbox: existing virtualenv, `chatterbox-tts` 0.1.7, port 8093.
- Loading one takes the exclusive lock, stops the holder, waits until that process is gone and free VRAM has recovered, checks free VRAM **before** weights load, then starts the requested server.
- Guards, same on all three: PyTorch memory fraction 0.70, refuse to load under 6 GB free RAM, refuse to speak under 3 GB free RAM or 1.5 GB free VRAM, one job at a time inside the process, 180 second deadline for a catalog line and 10 minutes when the request carries a reference clip, then the process exits.
- Idle unload at 10 minutes with no speech request. A render that is still sending lines holds the model. Unload is a process exit. Weights stay in the Hugging Face cache.
- The pill shows Kokoro, Vox, Chatterbox, or none, plus queue depth, plus “switching to …” during a swap.

**Done when.** In one sitting, one short Kokoro line returns audio and the pill shows Kokoro. In a later sitting, one Vox line, and the pill shows the swap. Chatterbox gets its own later sitting. Then, once, leave it idle 10 minutes and confirm the process is gone. Do not chain these in one session.

**Companion tools.** `speech_status`, `cancel_speech`, `list_catalog_voices`.

**Not yet.** A full scene stitch. Do not render a chapter to “see if the seat works.”

---

### Phase 4 — Hear a scene

**Why now.** This is the first version that is a writing tool. Everything after it is a better ear, a saved voice, or a file you can take away.

**Build**

Port the parser, roster matching, chunking, and cache. Change the stitch.

1. Parse the scene. Untagged text is Narrator. Tangled prose stays Narrator. Headings and transitions are silent. Parentheticals stay delivery notes and are not read as words.
2. Apply the lexicon to the text that will be spoken. The editor still shows the manuscript spelling. Chatterbox tags are not rewritten.
3. Cache key is the hash of spoken text, engine, model id, voice id, delivery instructions and tags, and the reference file’s path, size, and mtime. Gaps are not in the key. Playback speed is not in the key. Stored WAVs keep the engine’s native rate (24 kHz or 48 kHz).
4. Uncached lines run in engine groups: finish the resident engine, swap once, then the next engine. The joined file stays in script order. A cached line does not load its engine.
5. Split long turns near 500 characters for Kokoro and Vox, and near 1200 for Chatterbox. A split inside one speaker uses the 160 ms gap.
6. Stitch resamples every turn to 48 kHz mono, 16-bit, then inserts silence: 0 ms on the first turn, the project’s same-speaker gap (default 160), or the speaker-change gap (default 450). The current stitcher takes the rate from the first file. That goes away in this phase, even for a single-engine scene, so a later second engine does not change the join.
7. Write the scene WAV and the sentence timeline together. A stitch failure does not delete `cache/lines/`.
8. Gutter marks: filled (key on disk), hollow (would be synthesized), pulsing (this line is on the GPU now). The pill’s queue count is the hollow lines in the current job.

Vox receives the turn’s emotion as instructions. Chatterbox receives only tags that are actually in the line. A delivery note on a Kokoro line is ignored, and the card will say so once Cast exists.

**Done when.** A scene with a Kokoro narrator and one other speaker renders to a 48 kHz file. Changing one line and rendering again synthesizes that line only. You confirm that by the gutter and by the time the GPU is busy, not by a benchmark loop.

**Companion tools.** `render` (returns `job_id` immediately, emits progress), `list_roster`, `create_character`, `update_character`, `delete_character`, `merge_characters`, `assign_voice`, `get_lexicon`, `set_lexicon`. Roster edits can be API-only until phase 7 draws the cards. Auto-assign still gives a new name the default engine and the next palette color.

**Not yet.** The scrub bar. Playback in this phase can be a raw audio element pointed at the scene file, enough to listen once. The dock specified in phase 5 replaces it.

---

### Phase 5 — Player and follow-along

**Why now.** You have a scene file and a timeline. The dock is how you live with them.

**Build**

The only player is the HTML5 element in the dock. No ffplay.

- Play / pause. Back and forward 5 seconds. Scrub seeks on release. Time as `m:ss`. Speed 0.8, 1.0, 1.25, 1.5 via `playbackRate` only. Volume and mute stay in this browser.
- Scene loop is a dock toggle. It is not the Speak loop.
- Line marks from the timeline. Click a mark, or Alt-click a line, to seek to that line. On the phone, a long-press seeks.
- Listen mode highlights the active line in the speaker’s color. Write mode may show the same highlight and must not move the caret if you are typing.
- The viewport stays where you left it, during typing and during reading. **Follow the line** is off by default. On, the editor scrolls to the spoken line. A click while off jumps once.
- Media Session: project title, scene or chapter name, artist “PasteIt Studio”. Handlers for play, pause, seek backward, seek forward, and previous / next scene. Chapter-level next and previous arrive in phase 8, when a chapter assembly exists.
- One sound at a time. The dock is on Write, Cast, and Listen.

**Done when.** You play a rendered scene, jump to a line from the bar and from the script, type in the middle of playback without the page scrolling, and use Follow the line to catch up. On the phone, lock-screen play and pause work for that scene.

**Companion tools.** `get_player_state`, `player_control`.

---

### Phase 6 — Speak selection

**Why now.** The ear-check is the loop you use while rewriting a sentence. It has to be incapable of becoming the scene render.

**Build**

- Speak / Loop pill on a selection. Desktop right-click offers the same actions. Phone long-press opens the pill.
- The selection uses the same parser. A cue uses that card. No cue uses the speaker of the line above, or Narrator.
- Lexicon applies, same as a render.
- A highlight that matches a cached full turn plays that line file and does not call the GPU.
- Anything else is synthesized into `cache/previews/` and is not written into `cache/lines/` or the scene file.
- Loop replays that preview. After typing pauses for 400 ms, if the highlight or the card changed, synthesize again and swap on the next repeat. Keystrokes do not each call the GPU.
- A selection of more than one turn uses the same gaps and the 48 kHz resample, and is still a preview.
- Starting a scene render cancels an in-flight preview so they do not share the one job slot. Cancelling Speak drops a queued job. It does not kill a GPU process that is already mid-sentence.
- A cold model swaps immediately. The pill and the model pill say so. The scene player pauses for the preview and resumes afterward if it was playing.

**Done when.** You highlight a sentence, hear it, loop it, change a word, and hear the new take after you pause, with no new scene file on disk.

**Companion tools.** `speak_selection`, `empty_previews`.

---

### Phase 7 — Cast and the cloning station

**Why now.** Catalog voices already speak scenes. A saved clone is the first feature that changes the reference file and, through the cache key, marks one character stale.

**Build**

Cast is the roster. A card is a name, a color, and a voice: a catalog voice, or a saved clone. Pitch and effect sliders are not on the card. The pronunciation table opens from Cast.

**New voice**, from the card, is one full-screen station:

1. Get a take. Microphone (`MediaRecorder`), drop a `.wav` or `.mp3`, or speak a catalog voice on the test sentence. Kokoro can be that source. Recording does not go through MCP.
2. Trim on a wavesurfer.js 8.1.2 waveform with Regions. Keep 5 to 15 seconds. Shorter is refused (Chatterbox Turbo). Longer is refused with a warning. One action can cut head and tail silence. Playback before save is the trimmed region.
3. Pitch (−6 to +6 semitones, ffmpeg `rubberband` with `formant=preserved` and `pitchq=quality`), pace (0.8 to 1.3, `atempo`), and one space preset. The filtered take plays immediately. This step does not call the GPU. Presets: dry, hallway, cave, open air, telephone, radio, inner thought. Tune the echo delays by ear once, then freeze them. They are not extra sliders.
4. Level last: `loudnorm` to about −20 LUFS, then `alimiter` at −1.5 dBTP.
5. Clone test. You pick Chatterbox or Vox. It speaks “Hello, I am your new character voice.” using the filtered take as the reference. The test unloads whichever model made the source take, because there is one seat. Save stays disabled until this test has played. Discard throws the working take away.
6. Save writes `voices/clones/<project>/<character>.wav` at 48 kHz mono and sets the card’s reference and engine to the engine that passed the test. One file per character. Replacing it changes size or mtime, so that character’s lines go hollow and nobody else’s do.

A catalog voice you do not want to reshape is assigned on the card, and you skip the station. A second performance of the same person is a second character name.

On the phone the station opens. Drop and record are enough. Fine trim and the sliders are a desk task.

**Done when.** You save a clone, the card shows that voice, the next render re-speaks only that character, and a slider move during the station never loads a model until you run the clone test.

**Companion tools.** `create_take_from_file`, `create_take_from_catalog`, `trim_take`, `set_take_pitch`, `set_take_pace`, `set_take_space`, `preview_take`, `clone_test`, `save_voice`, `discard_take`. No microphone tool.

---

### Phase 8 — Bed, chapter playback, export

**Why now.** Export sums scene durations into chapter markers. Those durations exist once scenes render. The bed is a mix over files already on disk, so it does not belong on the GPU path.

**Build**

- One bed file per scene, supplied by you (WAV or MP3). The app ships no sound library. The bed loops to the scene length. It is not stored in the line cache.
- Studio audition mixes in the browser: speech element plus a looping bed, ducked from the timeline. Default about 6 dB down during speech, back over about 200 ms. Both are scene settings. Changing the bed re-mixes and does not re-speak.
- The exported mix is ffmpeg `sidechaincompress`, with `alimiter` on the sum. If the browser preview and the file disagree, the file is the authority and the preview is corrected.
- Export from Listen. Scope: this scene, this chapter, or the project. Format: MP3 or M4B. Ambient bed off by default.
- MP3 stays `libmp3lame -q:a 2`. ID3 title, author, and chapter name when the scope is a chapter. No chapter cue sheet inside the MP3.
- M4B: mix to 48 kHz first, AAC mono at 96 kbps with no bed, stereo AAC at 128 kbps when the bed is stereo. Chapter markers are the project’s chapters, timed by the sum of scene durations, including the gaps already in those scenes. A scene is not its own chapter unless you made it one. Cover image from the project. Extension `.m4b`.
- Export does not re-speak cached lines and does not upload anything. It returns a `job_id` because a book can outlast a tool-call timeout. The browser downloads the finished file.
- The scrub bar gains chapter marks when you are playing an assembled chapter. Previous / next in Media Session move by chapter in that mode, and by scene when you are playing one scene.
- Cache cleanup, three separate actions: empty previews, delete unused line audio for this project, re-speak this project (delete the line cache only).

**Done when.** A two-chapter project exports one `.m4b`. You open it in a player you actually use. Chapter skip lands on the right scene, the cover shows, and the file opens. A rain bed ducks under speech in the studio and in an export you opted into, and the line cache is unchanged.

**Companion tools.** `get_ambient_bed`, `set_ambient_bed`, `export_audio`, `export_status`, `delete_unused_lines`, `clear_project_lines`.

---

### Phase 9 — Companion pass

**Why now.** The tools from earlier phases are real only if one desktop agent can run a writing loop against the live studio.

**Build**

- Mount the MCP server (`mcp` 2.3.0, Streamable HTTP at `/mcp`) in the studio process, on the same bind as the API.
- A thin `pasteit-mcp` stdio command proxies to that running process for clients that only launch local commands.
- Optional resources, mirroring the read tools: `pasteit://studio/state`, `pasteit://project/{id}/tree`, `pasteit://project/{id}/roster`, `pasteit://scene/{id}/script`. Clients that ignore resources still have the tools.
- Read-only tools carry `readOnlyHint`. Destructive tools carry `destructiveHint`.
- Agent edits already go through `write_scene` / `replace_range` and the revision token. Finish the inline diff with Keep / Revert if phase 2 left it thin.
- Walk one real chapter with a desktop agent: retag a prose passage into `[Name]:` lines, render, and listen. The studio has no chat panel while that happens. The open tab updates from the WebSocket without a refresh.

**Done when.** That walk works once. A second agent is not required.

**Not in this version.** A model inside PasteIt, a fine-tune, microphone control from MCP, or general shell tools.

---

## Where the work lives

```
PasteItStudio/
  pasteit/
    __main__.py      phase 0   start, bind, open browser
    api.py           phase 0   HTTP. WebSocket arrives in phase 2
    store.py         phase 1   SQLite tree, roster, lexicon, revisions
    parser.py        phase 4   lifted
    roster.py        phase 4   lifted, pitch field dropped from the card
    cache.py         phase 4   lifted, key uses spoken text
    lexicon.py       phase 4   respelling, skips Chatterbox tags
    audio.py         phase 4   resample, then gaps, then scene WAV
    timeline.py      phase 4   lifted
    runner.py        phase 3   one GPU seat, idle unload
    speech.py        phase 3   lifted HTTP client
    fx.py            phase 7   ffmpeg filter graph for a take
    export.py        phase 8   MP3, M4B, bed mix
    mcp_server.py    phase 1–9 tools grow with the phases
  tts/               phase 3   the three servers, Kokoro on CUDA
  web/               phase 0   the two shells. Phase 2 fills the editor
  tests/             phase 0   parser, cache key, timeline, store. No server boot
```

## Left out of this version

On purpose, so a phase does not grow them “while we are here”:

- A Tk window, a tray, a native phone binary, or a second editor.
- Speaches, vLLM-Omni, bolo-speech, vocal-ai, pedalboard, `kokoro-onnx`, and `m4b-tool`.
- A chat panel, a model key, or a Whisper model on the GPU. Word-level karaoke waits, and if it is added later it runs on CPU only while the seat is free.
- IPA, per-line pitch, a per-scene voice switch on one card, an Act level, an ACX loudness preset, a shipped foley library, and chapter cue sheets inside MP3.
- Upgrading `torch` or `kokoro` in `~/.venvs/optimalx-voice`.
- Two of Kokoro, Vox, and Chatterbox mapped at the same time.

## How a phase ends

Stop at the **Done when** line. The next session starts at the next phase. A GPU check from phase 3 is not repeated as a warmup at the start of phase 4, 6, or 7. If a later phase needs a model, load it for the listen you are actually doing, then let the 10 minute timer unload it.
