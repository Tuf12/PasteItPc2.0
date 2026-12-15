# 00 — Studio shell

**Status.** Decided: PasteIt is a browser-based web studio with two dedicated layout shells (desktop and mobile) in one React codebase. `PasteItpc` still opens a Tk window unless you pass `--no-gui`. That Tk window is not part of 2.0. Starting PasteIt does not open it.

## What it is for

A writer should be able to draft, hear a line, and change a voice without the screen becoming a mixer. The phone should open the same studio over Tailscale and be good at listening and light edits.

## The three modes

One shell—built as **one React codebase with two dedicated layout shells** (a multi-column desktop studio and a touch-first mobile layout). Both share the same API, WebSocket sync, project/roster state, and audio player. The player dock stays on screen in all three modes.

**Write.** Project tree on the left. Script in the center. Cast opens on the right when you want it. This is the screen you sit in. The assistant is not a panel here. A desktop agent operates the studio through the MCP server in [07-writing-copilot.md](07-writing-copilot.md).

**Cast.** Character cards are the page. A card is a name, a color, and a voice: a catalog voice, or a voice you saved. Building a voice happens in the cloning station, which you open from the card and then leave. That station is where you run a take, change pitch, pace, and space, and save the clone. The pronunciation table for the project opens from Cast too. See [05-cloning-station.md](05-cloning-station.md) and [04-voice-manipulator.md](04-voice-manipulator.md).

**Listen.** The same script, with the line being spoken marked, chapter marks on the scrub bar, the optional ambient bed, and export. See [06-media-player.md](06-media-player.md), [09-follow-along.md](09-follow-along.md), [10-ambient-foley.md](10-ambient-foley.md), and [12-audiobook-export.md](12-audiobook-export.md).

On a phone, the mobile shell switches to a bottom navigation bar with full-width Write and Listen views, a slide-out drawer for the project tree, and Cast as a touch-friendly list of cards. Cloning stays available, though fine trimming and sliders are primarily a desk task.

## What is always visible

- The title of the scene.
- The model pill from [01-model-runner.md](01-model-runner.md): which model holds the GPU seat, and how many speech jobs are waiting.
- The player dock: play, pause, back 5 seconds, forward 5 seconds, time, speed. Details in [06-media-player.md](06-media-player.md).
- On Write, a mark on each spoken line: cached, stale, or generating. Details in [08-chunk-cache.md](08-chunk-cache.md).

## Editor

The center is a CodeMirror 6 editor, not a textarea. The Python parser remains the only parser. The editor colors speaker names from the roster and paints the follow-along highlight. It does not re-implement Fountain rules in JavaScript.

A selection shows a Speak / Loop pill. That pill is the ear-check on both desktop and phone. A right-click menu can offer the same action on the desktop. See [03-speak-selection.md](03-speak-selection.md).

## Where it runs

The FastAPI process on this PC serves the studio and the API on one port (8000 today). Bind it so only this machine and the Tailscale interface can connect. A single-user studio on your tailnet does not need accounts. Do not forward that port to the public internet.

You start PasteIt with a command, or with the PasteIt icon. That starts the server and opens the studio in its own browser window, with the PasteIt icon, separate from the browser you use for the internet. Closing that window does not stop the server or unload a model. The model runner does that on its own timer. Quitting the command stops the server and the speech processes.

There is no Tk window and no tray app. At the desk you get the multi-column desktop shell. On a phone over Tailscale, open the address PasteIt prints and add the page to the home screen. The phone uses the same PasteIt icon and opens the studio on its own, in the mobile shell.

## Libraries

React 19.3.1, Vite 8.4.2, and Tailwind CSS 4.3.5 are already in `PasteItpc/web`. Keep them. Add CodeMirror 6 (`@codemirror/view` 6.44.3 and the matching state, language, and commands packages). Versions are in [libraries.md](libraries.md).


