# PasteIt Studio — feature specs

Review set for PasteIt 2.0. Nothing in this folder is built yet. The running app is still `PasteItpc`. These docs say what 2.0 should do, what that app already does, and which libraries to use.

Checked against the web and the installed environments on **12 December 2026**. Version numbers live in [libraries.md](libraries.md). If a version there and a feature doc disagree, `libraries.md` wins.

## How to review

Read [00-studio-shell.md](00-studio-shell.md) and [01-model-runner.md](01-model-runner.md) first. Every other feature assumes that shell and that model policy. Then read the feature you care about and answer its **Review** questions. A reply can be as short as “00 and 01 approved, change the idle timeout in 01 to 2 minutes.”

## Build

The order we build this is [13-build-plan.md](13-build-plan.md). Spec numbers are not phase numbers. The first version you can hear is the end of phase 4.



Speech models are managed the way Speaches and Ollama manage models: one model resident, unload it when it is idle, keep the weights on disk. Kokoro, VoxCPM2, and Chatterbox share that one GPU seat. Kokoro uses the same PyTorch install as OptimalX and Eidos, on CUDA, not a second copy and not the ONNX build. Speaches itself is the wrong program to install. The reason is in [01-model-runner.md](01-model-runner.md).

## Specs

| Doc | Feature | Already in PasteItpc |
| --- | --- | --- |
| [00-studio-shell.md](00-studio-shell.md) | Web studio (one React app, dedicated desktop & mobile shells): Write / Cast / Listen. No Tk window. | `PasteItpc` still opens Tk unless `--no-gui`. 2.0 does not. |
| [01-model-runner.md](01-model-runner.md) | One GPU seat for Kokoro, Vox, or Chatterbox. Idle unload. | File lock so only one speech process loads. Kokoro is forced onto CPU and still takes the lock. No idle unload. |
| [02-multi-speaker.md](02-multi-speaker.md) | Script parser, roster, pauses | Parser, roster, 160 ms same-speaker / 450 ms speaker-change gaps |
| [03-speak-selection.md](03-speak-selection.md) | Highlight, speak, loop | `POST /api/speech/selection` and a selection pill in the web studio |
| [04-voice-manipulator.md](04-voice-manipulator.md) | Pitch, pace, and space, applied inside the cloner before you save | Speed and an instruction string. Pitch is stored and not applied. No lexicon, no FX |
| [05-cloning-station.md](05-cloning-station.md) | Run a take, alter it, clone it, save that voice | Reference WAV path on a character. No recorder, trimmer, or bake step |
| [06-media-player.md](06-media-player.md) | Scrub, skip, speed, chapters. The studio player is the only player. | HTML5 player in the web studio. The old Tk path used ffplay. |
| [07-writing-copilot.md](07-writing-copilot.md) | MCP server so a desktop agent can operate the whole studio. No in-app chat. | Not built |
| [08-chunk-cache.md](08-chunk-cache.md) | Re-speak only the line that changed. A re-baked voice changes the reference file, so that character’s lines go stale | Disk cache keyed by text, engine, voice, speed, instructions, reference file |
| [09-follow-along.md](09-follow-along.md) | Highlight the line being spoken | Sentence timeline from chunk durations. No word timings |
| [10-ambient-foley.md](10-ambient-foley.md) | One bed under the scene, ducked while someone talks | Not built |
| [11-project-tree.md](11-project-tree.md) | Project, chapter, scene | Flat library of documents |
| [12-audiobook-export.md](12-audiobook-export.md) | MP3 and chaptered .m4b | MP3 of one document |

## Hardware rules that show up in more than one spec

- Kokoro, VoxCPM2, and Chatterbox Turbo share one GPU seat. The seat holds one of them. Kokoro is the PyTorch pipeline on CUDA, from the shared `~/.venvs/optimalx-voice` install. PasteIt does not upgrade that environment.
- The GPU process is capped at 70% of VRAM and refuses to speak when less than 1.5 GB is free. Those numbers already exist in `pasteit/tts_lane.py`.
- A catalog speech call that runs longer than 180 seconds kills its process. A call that carries a new reference clip gets 10 minutes, because encoding that voice takes longer than a catalog line. The process still exits past that, so a stuck GPU job cannot hold the machine.
- PasteIt does not load a chat model and does not store a model key. A desktop agent operates the studio through MCP. See [07-writing-copilot.md](07-writing-copilot.md).
- Kokoro and Chatterbox emit 24 kHz. VoxCPM2 emits 48 kHz. A mixed scene is resampled to 48 kHz mono before it is joined. The current stitcher joins files as they are and will not mix those rates cleanly.

## What we are not adopting

| Candidate | Why it is out |
| --- | --- |
| Speaches as the voice server | TTS is Kokoro and Piper only. Last stable release is v0.8.3 (19 Sep 2025). It cannot run VoxCPM2 or Chatterbox. |
| vLLM-Omni for VoxCPM2 | The published recipe is sized for about 24 GB. This card is 16 GB. `voxcpm` 2.0.3 already runs here with the denoiser off. |
| bolo-speech | New (catalog project, v1.1.1), and it does not replace the VoxCPM2 path we already run. |
| vocal-ai | SSPL license. |
| pedalboard | GPL-3, and this machine’s ffmpeg already has the filters we need. |

