# Libraries and runtimes

Checked **12 December 2026** on this PC and against the package indexes. “Installed” means a virtualenv or a system package that PasteIt already uses. “Current” means the newest stable release found that day.

Python for the studio is **3.12** (the system interpreter is 3.12.3). VoxCPM requires `>=3.10,<3.13`. FastAPI 0.168 requires `>=3.11`. 3.12 satisfies both. Do not move the GPU environments to 3.13.

## Keep, and use these versions

### Speech

| Package | Version | Where it is | Role |
| --- | --- | --- | --- |
| `kokoro` | 0.9.4 | Installed in `~/.venvs/optimalx-voice`. This is also the current PyPI release. Same environment OptimalX Desktop and Eidos use. | GPU TTS. `KPipeline(..., device="cuda")` on torch 2.11.0+cu128. Weights `hexgrad/Kokoro-82M`. Do not `pip install` into this environment from PasteIt. |
| `voxcpm` | 2.0.3 | Installed in `PasteItpc/.venv-voxcpm`. Current PyPI release (11 May 2026). | GPU TTS. `VoxCPM.from_pretrained("openbmb/VoxCPM2", load_denoiser=False)`. Weights `openbmb/VoxCPM2`. Apache-2.0. |
| `chatterbox-tts` | 0.1.7 | Installed in `PasteItpc/.venv-chatterbox`. Current PyPI release (26 Mar 2026). | GPU TTS and cloning. `ChatterboxTurboTTS`. The GitHub repo has been retired research since August 2026. No newer package is coming from Resemble. MIT. |
| `torch` | 2.15.0+cu132 | Installed in both GPU virtualenvs. | Leave these environments as they are. Do not import torch from the API environment. |

`kokoro-onnx` 0.6.1 is current and is what Speaches uses. PasteIt does not use it. The PyTorch pipeline is the one already installed, and it is the one that runs on the GPU. The ONNX CUDA path has been measured growing an arena of about 7 GB.

### API

| Package | Installed in PasteItpc | Current on 12 Dec 2026 |
| --- | --- | --- |
| `fastapi` | 0.167.0 | 0.168.0 |
| `uvicorn` | 0.56.0 | 0.56.0 |
| `pydantic` | (pulled in by FastAPI) | 2.14.4 |

Move FastAPI to 0.168.0 the next time that environment is installed. Uvicorn is already current.

### Studio UI

Already in `PasteItpc/web/package.json`, and current on 12 Dec 2026:

| Package | Version |
| --- | --- |
| `react`, `react-dom` | 19.3.1 |
| `vite` | 8.4.2 (8 Dec 2026) |
| `@vitejs/plugin-react` | 6.3.1 |
| `tailwindcss`, `@tailwindcss/vite` | 4.3.5 |
| `lucide-react` | 1.90.0 |

Add when that screen is built:

| Package | Version | Used by |
| --- | --- | --- |
| `@codemirror/view` | 6.44.3 (10 Dec 2026) | The script editor. Pull `@codemirror/state`, `@codemirror/commands`, and `@codemirror/language` at the versions view 6.44.3 expects. Do not add a second Fountain parser in JavaScript. |
| `wavesurfer.js` | 8.1.2 (9 Dec 2026) | Cloning station waveform, regions, and record. Not the scene player. |

### Audio on this machine

ffmpeg **6.1.1-3ubuntu5**, already installed. Filters confirmed present with `ffmpeg -filters` and `ffmpeg -h filter=rubberband`:

`atempo`, `rubberband` (`formant` = `shifted` or `preserved`, `pitchq` = `quality`), `loudnorm`, `alimiter`, `aecho`, `highpass`, `lowpass`, `bandpass`, `sidechaincompress`, `afftdn`, plus encoders `libmp3lame` and `aac`.

That list covers the clone bake (pace, formant-preserving pitch, loudness, the space presets), bed ducking, MP3, and M4B. No extra DSP library.

### Companion

Python package `mcp` **2.3.0**, checked 13 December 2026. It publishes the studio tools to whatever desktop agent connects. PasteIt does not install a chat SDK. See [07-writing-copilot.md](07-writing-copilot.md).

## Do not install

| Project | Current line on 12 Dec 2026 | Why it is out |
| --- | --- | --- |
| [speaches](https://github.com/speaches-ai/speaches) | Stable v0.8.3 (19 Sep 2025). Pre-release v0.9.0-rc.3 (27 Dec 2025). | Right idea (load on demand, unload after `tts_model_ttl`, OpenAI speech API). Wrong engines: Kokoro ONNX and Piper only. Cannot run VoxCPM2 or Chatterbox. Kokoro-ONNX on CUDA has been measured near a 7 GB arena. |
| vLLM and vLLM-Omni | VoxCPM’s docs point at a recipe sized around 22 GB on a 24 GB card. | This GPU is 16 GB. `voxcpm` 2.0.3 already fits with the denoiser off (measured elsewhere around 7–9 GB including the desktop). |
| bolo-speech | 1.1.1 | New scheduler project. Does not replace the Vox path we run. |
| vocal-ai | current on PyPI | SSPL license. |
| pedalboard | 0.9.26 | GPL-3, and ffmpeg on this machine already has the filters. |
| m4b-tool | — | PHP packager. ffmpeg can write the chaptered `.m4b`. |

## Ports the current app uses

| Process | Port |
| --- | --- |
| PasteIt API and studio | 8000 |
| VoxCPM2 | 8091 |
| Kokoro | 8092 |
| Chatterbox Turbo | 8093 |

The model runner keeps those three speech processes as the backends. One of them holds the GPU. See [01-model-runner.md](01-model-runner.md).
