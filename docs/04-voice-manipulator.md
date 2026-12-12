# 04 — Voice manipulator

**Status.** A character card stores `speed`, `pitch_semitones`, and `instructions`. Speed is applied. Pitch is stored and not applied, and it is not part of the cache key. There is no pronunciation table and no FX. This spec is the four controls writers actually mean by “manipulate the voice,” and which engine can honor each one.

## The four controls

They are separate. Mixing them up is how a telephone filter gets baked into a clone and can never be removed.

| Control | When it runs | Saved on |
| --- | --- | --- |
| Prosody | After synthesis, in ffmpeg | The character card |
| Delivery | Inside the model, as text or an instruction | The line, or the card’s default |
| Pronunciation | On the text, before synthesis | The project lexicon |
| FX | After synthesis, in ffmpeg | The character card, as a preset |

Prosody and FX are baked into that line’s cached WAV, and they are part of the cache key. Changing the telephone preset re-speaks that character’s lines only.

### Prosody

- **Speed.** 0.8 to 1.3 in 0.05 steps. Default 1.0. ffmpeg `atempo`, which changes pace and keeps pitch. Already how `apply_speed` works. The player’s 0.8 / 1.0 / 1.25 / 1.5 control is playback speed and does not re-render. These are different knobs. Playback speed is not stored on the card.
- **Pitch.** −6 to +6 semitones. Default 0. ffmpeg `rubberband` with `formant=preserved` and `pitchq=quality`. This machine’s ffmpeg 6.1.1 has that filter and that option. Preserving formants is what keeps a higher voice from sounding like a chipmunk and a lower voice from sounding like a slowed tape. Pitch and speed are independent.
- **Volume.** A per-character gain, default 0 dB, applied at stitch time so one cast member is not louder than the rest. Target after gain: about −20 LUFS integrated on the line, with a true-peak limit of −1.5 dBTP, using ffmpeg `loudnorm` and `alimiter`. Both filters are in the installed ffmpeg. This is level-matching, not a creative control.

Kokoro, Vox, and Chatterbox all go through this same ffmpeg pass. The models do not have to support pitch themselves.

### Delivery

What each engine can actually do:

| Engine | Delivery |
| --- | --- |
| VoxCPM2 | The card’s instruction string is the voice-design prompt (`speak with trembling hesitation`). A bracket emotion on the line is prepended to that prompt. Already true for emotions. |
| Chatterbox Turbo | Tags written in the line: `[laugh]`, `[chuckle]`, `[cough]`, `[sigh]`. The model was trained for those. A free-form instruction is not a Chatterbox control. The card can insert a chosen tag at the start of the line. It cannot invent new tags and expect them to work. Upstream is frozen at 0.1.7. |
| Kokoro | No delivery channel. The card hides the instruction field and shows that pace and pitch are the controls for this voice. |

A default delivery on the card applies to every line for that character unless the line has its own tag or emotion.

### Pronunciation

A project table, not a per-character table. Invented names show up in narration and in other people’s lines.

| Written | Spoken as |
| --- | --- |
| Xylar | ZY-lar |
| Targaryen | tar-GAIR-ee-en |

Each row is a whole word, case-insensitive, replaced in the text that is sent to the engine. The editor keeps the manuscript spelling. The cache key is the text **after** replacement, so changing `Xylar` re-speaks only the lines that contain it.

The spoken form is a respelling, not IPA. Kokoro, Vox, and Chatterbox do not share an IPA alphabet, and a respelling you can read is easier to fix by ear. If a respelling is still wrong, you change the row and Speak that line.

The table does not run on text inside a Chatterbox tag (`[laugh]` stays `[laugh]`).

### FX presets

One preset per character. Default is **Dry** (no filter). The preset is a named ffmpeg filter chain, applied after pitch and before the cache is stored.

| Preset | Filter, on the installed ffmpeg 6.1.1 |
| --- | --- |
| Dry | none |
| Hallway | `aecho` with a short delay and low decay |
| Cave | `aecho` with a longer delay |
| Open air | a very short, quiet echo |
| Telephone | `bandpass` about 300 Hz to 3.4 kHz |
| Radio | telephone band, plus light distortion via a hard clip and `lowpass` |
| Inner thought | `lowpass` around 1 kHz and a few dB down |

Exact echo delays get tuned by ear once, then frozen in the preset table. They are not sliders on the card. A card with six presets is a writing tool. A card with a parametric EQ is a DAW, and it can wait.

FX are performance choices. They are not baked into the clone WAV. The clone is the dry reference. See [05-cloning-station.md](05-cloning-station.md).

## Screen

On the character card, in Cast:

- Engine and voice.
- Speed and pitch sliders with the current number.
- Delivery field, worded for the engine that is selected.
- FX preset menu.
- A link to the project pronunciation table.
- **Speak a test line** uses [03-speak-selection.md](03-speak-selection.md) with the card’s current settings and the fixed sentence “Hello, I am your new character voice.” so you can hear a card change without rendering a chapter.

## Libraries

System ffmpeg 6.1.1. Filters confirmed on this machine: `atempo`, `rubberband` (including `formant=preserved`), `loudnorm`, `alimiter`, `aecho`, `bandpass`, `highpass`, `lowpass`. No pedalboard. pedalboard 0.9.26 is GPL-3 and duplicates filters ffmpeg already has here.

## Review

1. Is a respelling table acceptable, rather than IPA?
2. Is one FX preset per character, chosen from that list, enough for the first version?
3. Should pitch default to formant-preserving? This spec says yes.
4. Are the preset names (hallway, cave, open air, telephone, radio, inner thought, dry) the right set?
