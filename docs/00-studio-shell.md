# 00 — Studio shell

**Status.** Decided: PasteIt has one GUI, the web studio. `PasteItpc` still opens a Tk window unless you pass `--no-gui`. That window is not part of 2.0. Starting PasteIt does not open it.

## What it is for

A writer should be able to draft, hear a line, and change a voice without the screen becoming a mixer. The phone should open the same studio over Tailscale and be good at listening and light edits.

## The three modes

One shell. The player dock stays on screen in all three.

**Write.** Project tree on the left. Script in the center. The right side opens either the cast of this scene or the copilot, one at a time. This is the screen you sit in.

**Cast.** Character cards are the page. Each card is engine, voice, delivery, and one FX preset. The pronunciation table for the project opens from here. The cloning station is a full-screen step off a card, then you come back. See [04-voice-manipulator.md](04-voice-manipulator.md) and [05-cloning-station.md](05-cloning-station.md).

**Listen.** The same script, with the line being spoken marked, chapter marks on the scrub bar, the optional ambient bed, and export. See [06-media-player.md](06-media-player.md), [09-follow-along.md](09-follow-along.md), [10-ambient-foley.md](10-ambient-foley.md), and [12-audiobook-export.md](12-audiobook-export.md).

On a phone the three modes are a bottom bar. Write and Listen use the full width. Cast can be a list of cards. Cloning stays available and does not have to feel as quick as it does at the desk.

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

Closing the browser does not stop the server or unload a model. The model runner does that on its own timer. Quitting PasteIt stops the server and the speech processes.

There is no second window. No Tk window, no tray app, no desktop frame around the page. You start PasteIt with a command, or with a desktop shortcut that runs that same command. The command starts the server and opens the studio in the browser you already use. At the desk that is the PC browser. Away from the desk it is the phone browser over Tailscale. Same GUI.

## Libraries

React 19.3.1, Vite 8.4.2, and Tailwind CSS 4.3.5 are already in `PasteItpc/web`. Keep them. Add CodeMirror 6 (`@codemirror/view` 6.44.3 and the matching state, language, and commands packages). Versions are in [libraries.md](libraries.md).

## Review

1. Are Write, Cast, and Listen the right three modes, with the player always docked?
2. Should the phone hide Cast behind one extra tap, or keep it on the bottom bar?
