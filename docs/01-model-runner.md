# 01 — Model runner

**Status.** Decided: Kokoro runs on the GPU, on the same seat as VoxCPM2 and Chatterbox. One of those three is loaded. The other two are not running.

`PasteItpc` hides the GPU from Kokoro (`CUDA_VISIBLE_DEVICES=""` and `KPipeline(..., device="cpu")`) and still takes the exclusive lock, so a CPU Kokoro blocks a GPU model. Nothing unloads because it has been idle. This spec drops the CPU hide, keeps one seat, and adds idle unload.

## What you asked for

Speaches is the project people mean by “Ollama, but for voice.” That description is fair. It is the wrong server for this studio.

[speaches-ai/speaches](https://github.com/speaches-ai/speaches) (MIT) is an OpenAI-compatible speech server. You name a model on the request, it loads that model, and it unloads the model after it sits idle. `tts_model_ttl` defaults to 300 seconds. `0` unloads as soon as the request finishes. `-1` never unloads. Weights stay on disk.

Its text-to-speech engines are Kokoro (through `kokoro-onnx`) and Piper. It does not run VoxCPM2 or Chatterbox. The last stable release is **v0.8.3 (19 September 2025)**. The newest tag is the pre-release **v0.9.0-rc.3 (27 December 2025)**. As of 12 December 2026 that is the current line.

Kokoro-ONNX on CUDA has been measured growing an arena of about 7 GB, and a provider-order bug in the 0.8 line has put that build on CPU or on GPU depending on process start. PasteIt does not use that build. Kokoro here is the PyTorch pipeline, `KPipeline` with `device="cuda"`.

Two other “Ollama for speech” servers were checked and set aside:

- **vLLM-Omni** can serve `openbmb/VoxCPM2` on `POST /v1/audio/speech`. Its published recipe is about 22 GB on a 24 GB card (`gpu_memory_utilization: 0.9`). This card is 16 GB. The direct library path below already fits.
- **bolo-speech** v1.1.1 advertises the scheduler we want, including Chatterbox through an out-of-process plugin. It is a new project and it is not the VoxCPM2 server this machine already runs.
- **vocal-ai** can load a Chatterbox extra. Its license is SSPL. Skip it.

## The runner we will have

PasteIt is the supervisor. The three engines stay separate processes, each speaking `POST /v1/audio/speech`. The studio never imports `torch` in the API process. One process holds the GPU seat.

| Engine | Where it loads | Stays loaded? |
| --- | --- | --- |
| Kokoro 0.9.4, `KPipeline(device="cuda")` | The shared voice environment, `~/.venvs/optimalx-voice`, port 8092 today | While it holds the seat, and for the idle window after its last line |
| VoxCPM2 | Its own virtualenv, port 8091 today | Same rule. Loading it stops Kokoro and Chatterbox |
| Chatterbox Turbo | Its own virtualenv, port 8093 today | Same rule. Loading it stops Kokoro and Vox |

Kokoro-82M is the small one, on the order of a couple of gigabytes once it is on the card. It is still the resident model. It does not stay mapped next to Vox or Chatterbox. A narrator on Kokoro and a character on Vox costs one swap between those two, then the cache makes the next pass cheap.

### The shared Kokoro install

This is the same Kokoro OptimalX Desktop and Eidos already use. Same Python (`~/.venvs/optimalx-voice/bin/python`), same package (`kokoro` 0.9.4), same weights (`hexgrad/Kokoro-82M`), same voice ids. That environment’s PyTorch is **2.11.0+cu128**, a CUDA build. PasteIt 2.0 calls it the way OptimalX’s `KokoroRuntime` already can: `KModel` on CUDA and `KPipeline(..., device="cuda")`. It does not set `CUDA_VISIBLE_DEVICES=""`.

Eidos and OptimalX Desktop still start their worker with `--device cpu`, so a chat model can keep the card. PasteIt loading Kokoro on the GPU does not change those apps. Each process that loads the model allocates its own copy. PasteIt does not upgrade `kokoro` or `torch` inside `~/.venvs/optimalx-voice`. That environment belongs to the other apps too.

Vox and Chatterbox stay on their own virtualenvs and on **torch 2.15.0+cu132**. Those are not folded into the Kokoro environment, and the Kokoro environment is not folded into them.

### GPU seat

- Loading any of the three takes the exclusive lock. The runner stops the process that holds it, waits until that process is gone and free VRAM has recovered, then starts the requested one. The UI says what it is doing. The swap is not instant.
- Kokoro loads through the PyTorch pipeline above. Not through `kokoro-onnx`.
- Vox loads with `voxcpm` **2.0.3**, `VoxCPM.from_pretrained("openbmb/VoxCPM2", load_denoiser=False)`. Official card: about 8 GB. A 16 GB measurement (RTX 5080, same `voxcpm` 2.0.3, denoiser off, bf16) peaked around 7.1–9.2 GB for the whole GPU including the desktop. That is the path we keep. vLLM-Omni is not used on this card.
- Chatterbox loads with `chatterbox-tts` **0.1.7**, `ChatterboxTurboTTS.from_pretrained(device="cuda")`. NVIDIA’s Turbo TTS-only figure is about 2.3 GB. The GitHub repo has been retired research since August 2026. The weights and the 0.1.7 package stay, under MIT, with no upstream fixes coming. We keep it because the Stewie clone and the paralinguistic tags already run on it. New behavior has to keep working if a line is spoken by Kokoro or Vox instead.
- All three processes use the same guards: PyTorch memory fraction 0.70, refuse to speak under 1.5 GB free VRAM, refuse to load under 6 GB free RAM, refuse to speak under 3 GB free RAM, one speech job at a time inside the process. A catalog line has a 180 second deadline, then the process exits so it cannot pin the machine. A request that carries a reference clip gets 10 minutes, because the first pass encodes that voice before it speaks. The free-VRAM check happens before weights are allocated, not only inside a later speak call. `PasteItpc` checks only at speak time, after `from_pretrained`.
- VoxCPM’s Python range is `>=3.10,<3.13`. The studio stays on **Python 3.12**.

A scene is spoken in engine groups. Every uncached Kokoro line in the scene is synthesized while Kokoro is resident, then one swap, then every uncached line for the next engine. The joined file stays in script order. The runner does not swap on every speaker turn.

### Idle unload

A GPU model unloads when either of these happens:

- A line needs a different engine. The current engine finishes its group of lines, then unloads, then the next one loads.
- No speech request for **10 minutes**. The process exits, the lock drops, CUDA memory returns to the desktop. The Hugging Face cache keeps the weights, so the next start is a process start, not a download.

Kokoro is on this timer. It is a GPU resident like the other two.

`0` (unload after every line) is the wrong default. Vox’s cold start is on the order of a minute the first time and still many seconds after the weights are on disk. Unloading between lines of one scene would make table-reads feel broken and would thrash the card. Ten minutes covers a writing pause. A long render holds the model because requests are still arriving.

The pill shows which model holds the seat (Kokoro, Vox, Chatterbox, or none), how many speech jobs are waiting, and “switching to Vox” while a swap is in progress.

### What the runner will not do

- It will not keep two of Kokoro, Vox, and Chatterbox mapped at the same time. A mixed scene pays one swap per engine, then the chunk cache makes the next pass cheap. See [08-chunk-cache.md](08-chunk-cache.md).
- It will not load a chat model. Desktop agents operate the studio through MCP. See [07-writing-copilot.md](07-writing-copilot.md).
- It will not load a Whisper model onto the GPU for follow-along. Sentence marks come from the timeline. If we add word marks later, the aligner runs on CPU while the GPU seat is free, or after the GPU model has unloaded. See [09-follow-along.md](09-follow-along.md).

## Libraries

| Role | Choice | Version on 12 Dec 2026 |
| --- | --- | --- |
| Catalog voice, on the GPU | `kokoro` | 0.9.4 in `~/.venvs/optimalx-voice`, torch 2.11.0+cu128. Same install as OptimalX and Eidos. Do not upgrade it from PasteIt |
| Expressive GPU voice | `voxcpm` | 2.0.3, already installed, denoiser off |
| Clone / performance GPU voice | `chatterbox-tts` | 0.1.7, already installed. Upstream retired Aug 2026 |
| Vox and Chatterbox runtime | torch | 2.15.0+cu132 in those two virtualenvs. Separate from Kokoro’s 2.11.0+cu128 |
| API | fastapi, uvicorn, pydantic | 0.168.0, 0.56.0, 2.14.4. The API env has FastAPI 0.167.0 today. Move it to 0.168.0 when we next install. FastAPI 0.168 requires Python ≥ 3.11, which 3.12 satisfies |
| Not installed | speaches, vllm, bolo-speech, vocal-ai | See above |

## Review

1. Is “copy Speaches’ idle unload, do not run Speaches” the policy you want?
2. Is a 10 minute GPU idle timeout right, or do you want it shorter (2–5 minutes) so the desktop gets the card back sooner after a session?
3. Is keeping Chatterbox 0.1.7, knowing it will not be updated upstream, acceptable?
