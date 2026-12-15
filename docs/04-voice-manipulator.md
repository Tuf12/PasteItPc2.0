# 04 — Voice manipulator

**Status.** These controls are a step inside the cloning station, not a panel on the character card. You run a voice, change how it sounds, and save that result as the character’s voice. The steps are in [05-cloning-station.md](05-cloning-station.md). A character card today stores `speed`, `pitch_semitones`, and `instructions`. Speed is applied per line. Pitch is stored and not applied. That per-line pitch and pace path goes away. The saved clip carries them.

## What you change, then save

You are editing the take that becomes the clone. ffmpeg does this on the clip, so moving a slider does not call the GPU again.

| Control | What it does | Range |
| --- | --- | --- |
| Pitch | Higher or lower, with formants preserved (natural) or shifted (throat size) | −6 to +6 semitones. ffmpeg `rubberband` with `pitchq=quality` and `formant=preserved` (or `shifted`) |
| Formant Mode | Preserved keeps natural vocal tract size; Shifted alters throat scale (giant vs goblin) | Toggle (`preserved` / `shifted`) |
| Pace | Faster or slower on the take, pitch unchanged | 0.8 to 1.3. ffmpeg `atempo` |
| Warmth (Bass EQ) | Boost or cut lower chest resonance (180 Hz) | −10 to +10 dB. ffmpeg `bass` |
| Clarity (Treble EQ) | Boost or cut upper presence and air (3.5 kHz) | −10 to +10 dB. ffmpeg `treble` |
| Quiver (Vibrato) | Vocal flutter/tremble for age, fear, or supernatural effect | 0% to 100%. ffmpeg `vibrato` |
| Space / Effect | Acoustic environment or special character modulation | One preset, below |
| Level | Last step, after the other filters, so the saved file is even and not clipping | about −20 LUFS, true peak −1.5 dBTP. `loudnorm` then `alimiter` |

The player’s 0.8 / 1.0 / 1.25 / 1.5 control is how fast the scene plays back. It does not re-bake the voice.

| Preset | Filter, on the installed ffmpeg 6.1.1 |
| --- | --- |
| Dry | none |
| Hallway | `aecho` with a short delay and low decay |
| Cave | `aecho` with a longer delay |
| Open air | a very short, quiet echo |
| Telephone | `bandpass` about 300 Hz to 3.4 kHz |
| Radio | telephone band, plus a hard clip and `lowpass` |
| Inner thought | `lowpass` around 1 kHz and a few dB down |
| Cathedral | `aecho` large hall reverb |
| Megaphone | horn `bandpass` with slight acoustic drive |
| Robot | metallic `flanger` and bandpass comb filtering |
| Submerged | dark `lowpass` at 650 Hz with liquid dispersion |
| Next door | `lowpass` at 800 Hz wall dampening |

Exact echo delays get tuned by ear once, then frozen in that table. They are not extra sliders. If Sarah is sometimes in a hallway and sometimes on the phone, those are two saved voices (`Sarah` and `Sarah on the phone`), not a switch you flip per scene.

## What is not baked into the voice

**Pronunciation** is a project table. Invented names show up in narration and in other people’s lines, so they do not belong to one clone.

| Written | Spoken as |
| --- | --- |
| Xylar | ZY-lar |
| Targaryen | tar-GAIR-ee-en |

Each row is a whole word, case-insensitive, replaced in the text sent to the engine. The editor keeps the manuscript spelling. The cache key uses the text after replacement, so changing `Xylar` re-speaks only the lines that contain it. The spoken form is a respelling, not IPA. Kokoro, Vox, and Chatterbox do not share an IPA alphabet, and a respelling you can read is easier to fix by ear. The table does not touch text inside a Chatterbox tag (`[laugh]` stays `[laugh]`).

**A one-line delivery** stays on that line. Vox takes an instruction (`speak with trembling hesitation`) and a bracket emotion. Chatterbox takes tags it was trained on: `[laugh]`, `[chuckle]`, `[cough]`, `[sigh]`. A free-form instruction is not a Chatterbox control, and Chatterbox will not grow new tags. Kokoro has no delivery channel. If the whole character whispers, record or generate a whispered take and save that voice. A tag on one line is for the line that breaks the voice, not for the voice itself.

## Libraries

System ffmpeg 6.1.1. Filters confirmed on this machine: `atempo`, `rubberband` (including `formant=preserved`), `loudnorm`, `alimiter`, `aecho`, `bandpass`, `highpass`, `lowpass`. No pedalboard. pedalboard 0.9.26 is GPL-3 and duplicates filters ffmpeg already has here.

## Review

1. Is a respelling table acceptable, rather than IPA?
2. Are those seven presets the right set to bake into a saved voice?
3. Should pitch default to formant-preserving? This spec says yes.
