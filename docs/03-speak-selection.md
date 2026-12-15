# 03 — Speak selection

**Status.** `POST /api/speech/selection` accepts highlighted text, an optional speech override, and a loop flag. The web studio shows a Speak pill on a selection. Playback of a full document still goes through the library render. This spec is the ear-check: one snippet, in memory, no library write, able to loop while you edit.

## What you do

You highlight a sentence or a short exchange. Speak plays it now. Loop repeats it until you stop, or until you edit the highlighted text, in which case the loop refreshes that snippet only.

This never creates a library item, never advances the scene’s render, and never marks the rest of the scene stale.

## Rules

- The selection is parsed with the same parser as a scene. A highlight of `SARAH: We have to go.` uses Sarah’s card. A highlight with no cue uses Narrator, or the speaker of the line you were in if the editor can see the cue above the selection.
- The pronunciation table is applied before synthesis, same as a real render.
- If the selection matches an already-rendered full turn in the scene cache, Speak can play that cached WAV without touching the GPU.
- Otherwise, the snippet is synthesized into `cache/previews/` and played from there. It is not written into `cache/lines/`, so a mid-sentence audition cannot become the line the scene later stitches. “In memory” means the library and the scene file are untouched, and a failed synthesis leaves no scene file behind. Previews stay until you empty them. See [08-chunk-cache.md](08-chunk-cache.md).
- Loop replays that WAV. After you pause typing for **400 ms**, if the highlighted text or the card changed, the snippet is synthesized again and the loop swaps to the new take on the next repeat. Keystrokes do not each trigger a GPU call.
- Loop is for a selection, not for the whole scene. The player’s scene loop is a separate control. See [06-media-player.md](06-media-player.md).
- A selection longer than one turn is spoken as a short stitch: same gaps, same resample-to-48 kHz rule, still not written as the scene.
- Cancelling Speak drops the queued job if it has not started. It does not kill a GPU process that is mid-sentence unless the speech deadline hits (180 seconds for a catalog voice, 10 minutes when the line uses a reference clip). Starting a scene render cancels an in-flight selection preview so the two do not share the one GPU job slot.

## Screen

The pill sits at the selection: **Speak** and **Loop**. On a phone, a long-press opens the same pill. Desktop right-click includes Speak selection and Loop selection.

While a preview is generating, the pill shows that, and the model pill shows the queue. The scene player ducks or pauses for the duration of the preview so two sounds do not play at once.

## Hardware

A preview is one turn, or a handful. It uses the model runner like any other line. It must not be implemented by rendering the chapter and seeking. That is the behavior this feature exists to avoid.

## Libraries

No new library. The existing selection endpoint is the start. The player is the HTML5 element in [06-media-player.md](06-media-player.md), pointed at the preview URL for the length of the preview.

## Review

1. Is a 400 ms pause-after-typing the right moment to refresh a loop? Faster feels nervous on the GPU. Slower feels late.
2. Should a preview be allowed to fill the chunk cache, so the later scene render is free? This spec says yes.
3. If a preview needs the cold GPU model, should it swap immediately, or ask first? This spec swaps and shows it on the pill, because an ear-check that waits for a confirm dialog stops being an ear-check. A swap still unloads the other model first.
