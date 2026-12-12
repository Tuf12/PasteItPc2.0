# 08 — Chunk cache

**Status.** `pasteit/cache.py` stores WAVs on disk under `~/.local/share/pasteit/`, keyed by a SHA-256 of the spoken text, engine, model, voice, speed, instructions, and the reference file’s path, size, and modification time. A later render of an unchanged line reads that file and does not call the model. The key does **not** include pitch, FX, loudness, or the post-lexicon wording as a distinct step. Pitch is not applied yet, so the hole is latent. This spec says what the key must cover so a one-line edit stays a one-line render.

## What you do

You change line 12 of a 50-line scene. You render again. Line 12 is synthesized. The other 49 lines are read from disk and joined. The GPU was busy for one line.

You can see that. Each line in Write mode has a mark: cached, stale, or generating.

## The key

The key is the hash of everything that can change the sound of that line:

- The text **after** pronunciation replacement. The manuscript spelling stays in the editor. Two lines that speak the same phonemes share a cache entry.
- Engine, model id, voice id.
- Reference WAV identity: resolved path, size, and mtime. Already implemented. Re-saving a clone invalidates that character.
- Speed, pitch semitones, character gain.
- Delivery instructions and any emotion or Chatterbox tag that was sent.
- FX preset id.
- The DSP version: a short constant we bump if we change the ffmpeg filter for a preset, so old cached “telephone” lines are not reused after the filter changes.

The key does not include the gap before the line. Gaps are inserted at stitch time. Changing the scene’s pause from 450 ms to 300 ms re-joins the scene and does not re-speak it.

The key does not include playback speed. That is the player.

Sample rate of the stored WAV is the engine’s native rate (24 kHz or 48 kHz). Resample to 48 kHz happens at stitch, every time, and is cheap. See [02-multi-speaker.md](02-multi-speaker.md).

## When a line is stale

- Its text, after the lexicon, no longer matches the key.
- Its character card changed any keyed field.
- A lexicon row changed the spoken form of a word in the line.
- The DSP version constant changed.

Editing line 12 does not open the other lines. Rendering does not walk the scene looking for work beyond a key compare.

## Joining

Uncached lines are synthesized in order, one GPU job at a time, through the model runner. If line 12 is Chatterbox and line 13 is Vox, that is one model swap between them, then each result is stored. The next render of those lines is a file read even if the models swap again.

The stitch reads cached WAVs plus the new one, resamples, inserts silence, and writes the scene file and the timeline. A stitch failure does not delete the chunk cache.

Selection preview uses this same key, so a line you auditioned is free when you render. See [03-speak-selection.md](03-speak-selection.md).

## Housekeeping

The cache is content-addressed. Orphan files (no scene points at them) are not deleted during a render. A manual **Clear audio cache** already exists as `POST /api/cache/clear`. It stays. There is no background sweep that could delete a line you are about to reuse.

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

## Review

1. Should auditioned lines land in the same cache as rendered lines? This spec says yes.
2. Is “clear cache” manual, with no automatic deletion, what you want?
3. Is a gutter mark on every line useful, or only a count in the pill (“3 lines to render”)? This spec wants both.
