# 05 — Cloning station

**Status.** A character can store `reference_wav_path`. Chatterbox uses that path for the `clone` voice, and Vox uses it as reference audio. There is no recorder, no trimmer, and no loudness pass. This spec is the short studio you open from a character card, then leave.

## What you do

From a character card you choose **New voice**. You record from the microphone or drop a WAV or MP3. You trim the clip to the words you want. The app matches its loudness. You hear “Hello, I am your new character voice.” in that clone. You save, and the card now points at that file.

You are not arranging a session. You are making one reference clip.

## Rules

- The clip is one take, one speaker, dry. No music, no second person, no telephone preset. FX from [04-voice-manipulator.md](04-voice-manipulator.md) are applied later, on the synthesized line, so you can take the telephone off without re-recording.
- Length after trim: **5 to 15 seconds**. Chatterbox Turbo’s own server rejects a reference shorter than about 5 seconds. Vox clones from a short reference too, and a clip in this range is enough for both. Longer than 15 seconds is cut off with a warning, not silently used, because a long reference with a cough in the middle makes a worse clone.
- Trim is a waveform with draggable ends. Silence at the head and tail can be cut with one action. You can also drag. Playback of the trimmed region only, before you commit.
- Loudness: ffmpeg `loudnorm` to about −20 LUFS, then `alimiter` at −1.5 dBTP, saved as **48 kHz mono WAV**. Both engines resample on the way in. Storing one rate means the file you audition is the file they clone from.
- The test sentence is synthesized through the card’s engine, using this clip as the reference, and played with Speak selection. It is not written into the scene. If the card’s engine is Kokoro, the station tells you Kokoro does not clone, and asks you to switch the card to Chatterbox or Vox before the test. Kokoro stays a catalog voice (`bm_george` and the rest).
- Save writes `voices/clones/<project>/<character>.wav` under the PasteIt data directory, updates `reference_wav_path`, and sets the voice to the clone entry for that engine. Replacing a clip changes the file’s size and time, which the cache key already includes, so that character’s lines go stale and nobody else’s do.
- The original drop or recording is discarded after save. One clip per character. A second save replaces it.

## Screen

A full-screen step, not a tab you leave open:

1. Record or drop.
2. Waveform trim.
3. Test sentence and Save / Discard.

Record uses the browser microphone (`MediaRecorder`). Drop accepts `.wav` and `.mp3`. The waveform is wavesurfer.js 8.1.2, including its Regions plugin for the trim handles. That release is current as of 9 December 2026.

On the phone, drop-a-file and a simple record button are enough. Fine trim can be fiddly on a small screen. That is acceptable. Cloning is a desk task that should still open on the phone.

## Hardware

The test sentence is one GPU job. It follows the model runner. Recording and trimming do not load a model. If Chatterbox is cold and the card uses it, the test pays one load, then the model stays until the idle timer.

Microphone audio stays on this PC. It is not sent anywhere except the local speech process as a reference file.

## Libraries

| Piece | Library |
| --- | --- |
| Waveform and trim handles | wavesurfer.js 8.1.2 |
| Record in the browser | `MediaRecorder` plus the wavesurfer Record plugin, same package |
| Decode, resample, loudness, limit | ffmpeg 6.1.1 already installed (`loudnorm`, `alimiter`) |
| Clone engines | Chatterbox Turbo 0.1.7 or VoxCPM2 2.0.3, unchanged |

## Review

1. Is 5–15 seconds the clip length you want to enforce?
2. Is one saved clip per character enough, with replace-on-save?
3. Should Kokoro be blocked from this station, as this spec says, since it cannot clone?
