# 08 — Chunk cache

**Status.** `pasteit/cache.py` stores WAVs on disk under `~/.local/share/pasteit/`, keyed by a SHA-256 of the spoken text, engine, model, voice, speed, instructions, and the reference file’s path, size, and modification time. A later render of an unchanged line reads that file and does not call the model. Pitch, pace, and space are baked into the saved reference, so they do not need their own fields. Re-saving that voice changes the file, and the key already includes the file. This spec says what the key must cover so a one-line edit stays a one-line render.

## What you do

You change line 12 of a 50-line scene. You render again. Line 12 is synthesized. The other 49 lines are read from disk and joined. The GPU was busy for one line.

You can see that. Each line in Write mode has a mark: cached, stale, or generating.

## The key

The key is the hash of everything that can change the sound of that line:

- The text **after** pronunciation replacement. The manuscript spelling stays in the editor. Two lines that speak the same phonemes share a cache entry.
- Engine, model id, voice id.
- Reference WAV identity: resolved path, size, and mtime. Already implemented. Re-saving a clone invalidates that character, which is how a new pitch or a new space preset takes effect.
- Delivery instructions and any emotion or Chatterbox tag that was sent with the line.

The key does not include the gap before the line. Gaps are inserted at stitch time. Changing the scene’s pause from 450 ms to 300 ms re-joins the scene and does not re-speak it.

The key does not include playback speed. That is the player.

Sample rate of the stored WAV is the engine’s native rate (24 kHz or 48 kHz). Resample to 48 kHz happens at stitch, every time, and is cheap. See [02-multi-speaker.md](02-multi-speaker.md).

## When a line is stale

- Its text, after the lexicon, no longer matches the key.
- Its character card changed any keyed field, including a new saved voice. Re-baking the clone changes the reference file’s size or time, so that character’s lines are stale.
- A lexicon row changed the spoken form of a word in the line.

Editing line 12 does not open the other lines. Rendering does not walk the scene looking for work beyond a key compare.

## Joining

Uncached lines are synthesized in order, one GPU job at a time, through the model runner. If line 12 is Chatterbox and line 13 is Vox, that is one model swap between them, then each result is stored. The next render of those lines is a file read even if the models swap again.

The stitch reads cached WAVs plus the new one, resamples, inserts silence, and writes the scene file and the timeline. A stitch failure does not delete the chunk cache.

Selection previews (`speak_selection`) use a **separate, temporary preview cache** so mid-sentence or isolated auditions never affect full-turn prosody in the scene cache. See [03-speak-selection.md](03-speak-selection.md).

## What is kept, and where

Nothing is deleted on a timer or because a folder got large. Files are split so the book and the scratch pile are not the same thing, and you delete a pile on purpose.

| Kind | What it is | Folder |
| --- | --- | --- |
| The book | Drafts, roster, lexicon, saved clone WAVs, and the stitched scene and chapter files the player and export actually play | With the project |
| Line cache | One WAV per rendered speaker turn. This is why editing line 12 does not re-speak the other 49. A file stays while any scene still uses that key. After an edit, the old WAV is unused, and it stays until you delete unused line audio | `cache/lines/` |
| Scratch | Speak-selection previews, and a cloning take that has not been saved yet | `cache/previews/` and the cloning working folder |

A Speak preview never writes into `cache/lines/`. If the highlight is already a full rendered turn, Speak plays that line file. Anything else is scratch. See [03-speak-selection.md](03-speak-selection.md).

## Cleanup

You choose. The studio lists the three actions separately so emptying scratch cannot touch a rendered scene.

- **Empty previews.** Deletes `cache/previews/` and unsaved cloning takes. Saved voices and scene audio stay.
- **Delete unused line audio** for this project. Deletes line WAVs no scene still points at (old wording, an old voice). Lines the book still uses stay.
- **Re-speak this project.** Deletes this project’s line cache. The next render speaks those lines again. The text, the saved voices, and the last stitched files stay until that render replaces them.

Cache hits should be a file stat and a read. The existing code already treats an empty file as a miss.

## Screen

A mark in the gutter:

- Filled: this line’s key is on disk.
- Hollow: the line would be synthesized on the next render.
- Pulsing: this line is the one in the GPU now.

The model pill’s queue count is the number of hollow lines in the current job, not the number of lines in the scene.

## Hardware

This is the feature that keeps a chapter edit from heating the 5060 Ti. The runner’s idle unload does not throw the cache away. Unloading Vox and loading it an hour later still finds yesterday’s WAVs.

## Libraries

No new library. SHA-256 and a two-level directory of WAV files, as `AudioCache` already does. ffmpeg only at stitch and for the DSP baked into a newly synthesized line.
