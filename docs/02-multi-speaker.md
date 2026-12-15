# 02 — Multi-speaker reading

**Status.** `pasteit/parser.py` and `pasteit/roster.py` already split a document into speaker turns and map each name to an engine, voice, speed, pitch field, instruction string, reference WAV, and color. `PasteItService._prepare_script_segments` already inserts 160 ms between turns by the same speaker and 450 ms when the speaker changes (`CHUNK_GAP_MS` is 160). Emotion text is prepended to VoxCPM2 instructions only. This spec locks that behavior and fills the gaps a writer will hit.

## What you do

You write in any of the forms below. The roster fills itself with names it has not seen. You open Cast and point each name at a voice. You render the scene. Each turn goes to that voice. The turns are joined with a short breath between them.

You can also leave a block as prose. Untagged text is the Narrator.

## Forms the parser accepts

Already implemented, in this order:

1. Bracket tag, optional delivery: `[Sarah (whisper)]: We have to go.`
2. Inline cue: `SARAH: We have to go.` or `Sarah (whisper): We have to go.`
3. Screenplay cue: a line that is only the character name, optional parenthetical, then the dialogue on the following lines.
4. Prose, when heuristics are on: `"We have to go," Sarah whispered.` and `Sarah whispered, "We have to go."` The verb list is the one in `parser.py` (`said`, `whispered`, `shouted`, and the rest).
5. Anything left over is Narrator.

A name is case-insensitive in the roster. `Sarah` and `SARAH` are one character. The color on the card is the color in the editor gutter.

Fountain action lines, scene headings (`INT. KITCHEN - NIGHT`), and transitions (`CUT TO:`) are not spoken. Parentheticals (`(beat)`) are kept as delivery notes. They are not read aloud as words.

The parser does not use embeddings to guess who is speaking. If a prose passage is too tangled for the verb rules, you ask the desktop agent to retag it, and it rewrites the scene through the tools in [07-writing-copilot.md](07-writing-copilot.md). The parser does not do that in the background. A wrong guess is worse than Narrator reading the line.

## Roster

One roster per project, shared by every scene. A character card stores:

| Field | Used for |
| --- | --- |
| Name | Match against the script |
| Engine | `kokoro`, `voxcpm2`, or `chatterbox`. A saved clone is `voxcpm2` or `chatterbox`. Kokoro is a catalog voice, or the source of a take you then clone |
| Voice | Kokoro id (`bm_george`), a Vox preset, a Chatterbox voice (`builtin`, `stewie`), or `clone` |
| Reference WAV | The saved voice from the cloning station. Empty for a catalog voice you did not reshape. See [05-cloning-station.md](05-cloning-station.md) |
| Instructions | Optional per-line delivery. Vox uses it as a prompt. Chatterbox only honors its own tags. Not a pitch or effect setting |
| Color | Editor and roster |

Auto-assign gives a new name the project’s default engine and the next palette color. It does not invent a personality. You set the voice.

Changing a card marks that character’s cached lines stale. Other characters stay cached. See [08-chunk-cache.md](08-chunk-cache.md).

## How a scene is spoken

1. Parse the scene into turns.
2. Apply the project pronunciation table to each turn’s spoken text. The editor still shows the spelling you wrote. See [04-voice-manipulator.md](04-voice-manipulator.md).
3. Look up the card. Kokoro, Vox, and Chatterbox are all GPU engines and only one is loaded. Uncached lines are grouped by engine: finish every line for the resident engine, swap once, then the next engine. The joined audio stays in script order. See [01-model-runner.md](01-model-runner.md).
4. For each turn, reuse the cached WAV or synthesize that turn only. A cached line does not load its engine.
5. Resample every turn to **48 kHz mono, 16-bit** before joining. Kokoro and Chatterbox are 24 kHz. VoxCPM2 is 48 kHz. The current concat step uses the first file’s rate for the silence and will not mix the two cleanly. This resample is required the moment a scene contains more than one engine.
6. Insert silence in front of a turn: **0 ms** on the first turn, **160 ms** if the speaker did not change, **450 ms** if the speaker changed. Both numbers are project settings, with those defaults.
7. Write the scene WAV and the sentence timeline together.

Long turns are split near 500 characters for Kokoro and Vox (the servers cap at 2500) and near the Chatterbox cap of 1200. A split in the middle of one speaker uses the 160 ms gap, not the 450 ms gap.

Vox receives the turn’s emotion as part of `instructions`, which it already does. Chatterbox receives paralinguistic tags that are actually in the line (`[laugh]`, `[chuckle]`, `[sigh]`). Kokoro has no emotion channel. A delivery note on a Kokoro line is ignored, and the card says so, rather than the app pretending the whisper happened.

## Screen

Write mode shows the speaker color in the gutter. Cast mode is the roster. A scene that needs a GPU swap shows that in the model pill before the next engine’s lines start, with a count of how many lines are actually uncached.

## Libraries

No new parser package. The Python parser stays the source of truth so the editor and the synthesizer cannot drift. Joining and resampling use the system **ffmpeg 6.1.1**, which is already on this machine. `atempo` is present in that build.

## Review

1. Are 160 ms (same speaker) and 450 ms (new speaker) the pauses you want as defaults?
2. Should tangled prose stay as Narrator until you ask the agent to tag it? This spec says yes.
3. Should scene headings and `CUT TO:` stay silent? This spec says yes.
