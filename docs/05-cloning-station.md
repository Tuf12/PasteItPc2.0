# 05 — Cloning station

**Status.** A character can store `reference_wav_path`. Chatterbox uses that path for the `clone` voice, and Vox uses it as reference audio. There is no recorder, no trimmer, and no loudness pass. This spec is the screen where you make a saved voice: get a take, alter it with the manipulator, hear the clone, and save it. The manipulator controls are in [04-voice-manipulator.md](04-voice-manipulator.md). They are this screen, not a separate one.

## What you do

From a character card you choose **New voice**.

1. **Get a take.** Record from the microphone, drop a WAV or MP3, or speak a catalog voice (a Kokoro voice such as `bm_george`, the Chatterbox built-in voice, Stewie, or a Vox preset) on the test sentence.
2. **Trim.** Cut silence, a cough, or a click. Keep 5 to 15 seconds.
3. **Alter.** Pitch, pace, and one space preset. Each change plays the filtered take immediately. That preview is ffmpeg on the clip you already have. It does not call the GPU.
4. **Clone.** Chatterbox or Vox speaks a new sentence, “Hello, I am your new character voice.”, using the filtered take as the reference. This is the check that the saved voice will actually sound like what you shaped. The filtered take and the clone are not the same sound. The take is the reference. The clone is the model imitating it.
5. **Save.** The filtered take is the character’s voice. The card points at that file, and the engine on the card is the engine that just passed the clone test.

You leave the station after save. The card shows the saved voice. It does not show pitch and effect sliders.

## Rules

- The source take is one speaker, with no music and no second person. The space preset is applied by you, on purpose, before save. It is part of the voice.
- Length after trim: **5 to 15 seconds**. Chatterbox Turbo rejects a reference shorter than about 5 seconds. Vox clones from a short reference too. Longer than 15 seconds is refused with a warning, because a long reference with a cough in the middle makes a worse clone.
- Trim is a waveform with draggable ends. Silence at the head and tail can be cut with one action. Playback before save is the trimmed region only.
- Level-matching is the last filter, after pitch, pace, and space: ffmpeg `loudnorm` to about −20 LUFS, then `alimiter` at −1.5 dBTP. The stored file is **48 kHz mono WAV**. Both clone engines resample on the way in. The file you approved is the file they imitate.
- Kokoro can be the voice you start from. Kokoro cannot speak the saved clone, because it does not take a reference clip. The clone test and the card’s engine are Chatterbox or Vox. You pick which one on this screen before the test. Kokoro, Vox, and Chatterbox share one GPU seat, so the clone test unloads whichever model produced the source take.
- A catalog voice you do not want to reshape still works the old way: assign `bm_george`, Stewie, or a Vox preset on the card and skip this station.
- Save writes `voices/clones/<project>/<character>.wav` under the PasteIt data directory and sets `reference_wav_path`. Replacing a voice changes the file’s size and time, which the cache key already includes, so that character’s lines go stale and nobody else’s do.
- One saved voice per character. A second save replaces it. A second performance (the phone version of the same person) is a second character name with its own saved voice.

The clone test is one GPU job. It is not written into the scene. Recording, trimming, and the slider preview do not load a model. Microphone audio stays on this PC.

## Screen

A full-screen step off the character card:

1. Record, drop, or speak a catalog voice.
2. Trim.
3. Pitch, pace, space. The filtered take loops while you adjust.
4. Choose Chatterbox or Vox, play the clone test, then Save or Discard.

Record uses the browser microphone (`MediaRecorder`). Drop accepts `.wav` and `.mp3`. The waveform is wavesurfer.js 8.1.2, including its Regions plugin for the trim handles. That release is current as of 9 December 2026.

On the phone, drop-a-file and a simple record button are enough. Fine trim and the sliders are a desk task. The station still opens on the phone.

## Libraries

| Piece | Library |
| --- | --- |
| Waveform, trim, record | wavesurfer.js 8.1.2 and its Record plugin. Capture is `MediaRecorder` |
| Pitch, pace, space, loudness | ffmpeg 6.1.1 already installed. Filters in [04-voice-manipulator.md](04-voice-manipulator.md) |
| The saved voice | Chatterbox Turbo 0.1.7 or VoxCPM2 2.0.3 |

## Review

1. Is 5–15 seconds the clip length you want to enforce?
2. Is one saved voice per character enough, with a second character name when the same person needs a second performance?
3. Is the split right: slider preview is the filtered take, and Save is blocked until Chatterbox or Vox has spoken the test sentence from that take?
