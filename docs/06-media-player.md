# 06 — Media player

**Status.** The only player is the one in the web studio. It already uses an HTML5 audio element: play, pause, scrub, elapsed time, duration, volume, mute, a playback rate, loop, and the Media Session API for lock-screen controls (play, pause, seek ±5 seconds). The old Tk window played by shelling out to ffplay or mpg123. That window is not part of 2.0, and neither is ffplay. This spec is the dock, plus the chapter marks it does not have yet.

## What you do

You render a scene, or you open a scene that already has audio. The dock plays it. You scrub, skip, change speed, and jump to a line or a chapter. On the phone, the lock screen shows the scene title and the same transport buttons.

## Dock

Always visible under Write, Cast, and Listen.

| Control | Behavior |
| --- | --- |
| Play / Pause | Toggles the HTML5 element. One sound at a time. A Speak-selection preview pauses the scene and resumes it afterward if it was playing. |
| Back 5 s / Forward 5 s | Seek relative to the current time, clamped to the scene. |
| Scrub | Dragging seeks on release, not on every pixel, so a long scene does not stutter. The bar shows elapsed and duration as `m:ss`. |
| Speed | 0.8, 1.0, 1.25, 1.5. This is `playbackRate` on the element. It does not re-render and it does not change the character’s `atempo` speed. |
| Volume / mute | Local to this browser. Not saved on the project. |

Loop for the whole scene is a dock toggle. Loop for a highlight is the Speak pill, and it is not this toggle. See [03-speak-selection.md](03-speak-selection.md).

## Marks on the bar

Two layers, both from data we already know how to store:

- **Line marks** from the sentence timeline. Clicking a mark seeks to that line’s start. Listen mode also highlights the line. See [09-follow-along.md](09-follow-along.md).
- **Chapter marks** once a project has chapters. They are the chapter starts inside an assembled book, and they are the same times written into an `.m4b`. See [11-project-tree.md](11-project-tree.md) and [12-audiobook-export.md](12-audiobook-export.md). A single scene has line marks only.

The bar does not show a waveform of the whole book. A two-hour waveform is the wrong tool in a writing dock. The cloning station has the waveform, because there you are trimming.

## What plays

The element’s source is the scene render, the chapter assembly, or a selection preview. Sources are URLs on the PasteIt server. The browser streams them. Nothing shells out to ffplay.

Media Session metadata is the project title, the scene or chapter name, and “PasteIt Studio” as the artist. Handlers: play, pause, seekbackward, seekforward, and previoustrack / nexttrack bound to the previous and next line mark. Those handlers already exist in part in `web/src/App.jsx`. Next and previous line are the addition.

If the tab is backgrounded on the phone, playback continues. That is the point of the Media Session path and of serving real audio files rather than a live ffplay window on the PC.

## Libraries

The platform audio element and the Media Session API. No player library. wavesurfer.js is reserved for the cloning trimmer, where a waveform is the interface.

## Review

1. Are 0.8, 1.0, 1.25, and 1.5 the playback speeds you want, with character pace staying a separate control on the card?
2. Should next/previous on the lock screen move by line? This spec says yes.
3. Is skipping a full-book waveform in the dock acceptable? This spec says yes.
