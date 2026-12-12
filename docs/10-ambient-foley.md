# 10 — Ambient bed

**Status.** Not built. Speech is dry except for the character FX presets. This spec adds one optional background file per scene, ducked while someone is speaking.

## What you do

In Listen mode you attach a file to the scene: rain, a quiet room, wind. You set how loud it is when nobody is talking, and how far it ducks while a line is playing. You hear it in the studio player. Export can include it or leave it off. See [12-audiobook-export.md](12-audiobook-export.md).

## Rules

- One bed per scene. It loops to the scene length. It is not a multi-track mixer, and it is not tied to a character.
- The bed is a file you supply (WAV or MP3). The app does not ship a sound library in the first version.
- Ducking follows the sentence timeline. While a line is active, the bed is quieter. In the gaps, it returns. The default is about 6 dB down during speech, back over roughly 200 ms. Both numbers are scene settings.
- Implementation is ffmpeg, using the timeline as the sidechain. `sidechaincompress` is in the installed ffmpeg 6.1.1. The speech track is the sidechain key. The bed does not get encoded into each character’s chunk cache. It is mixed at stitch and at playback-preview time. Changing the bed, or the duck amount, re-mixes and does not re-speak.
- Character FX (hallway, telephone, inner thought) stay on the voice. The bed is under the whole scene. A telephone line does not put the rain through the telephone filter.
- Playback in the studio can mix in the browser: speech element plus a looping bed element, with the duck scheduled from the timeline, so you can audition a bed without a new render. The exported file is the ffmpeg mix, so what you export is not dependent on the browser’s clocks. If those two ever disagree, the export is the one that matters, and the preview should be corrected to match it.

## Hardware

No GPU. Remixing a scene is an ffmpeg pass over files already on disk.

## Libraries

ffmpeg 6.1.1 (`sidechaincompress`, `alimiter` on the mix so the sum does not clip). No new audio library.

## Review

1. Is one looping file per scene, with a single duck amount, enough?
2. Should export default to including the bed, or default to dry speech with the bed as an option? This spec leaves that choice on the export sheet, default **off**, so a table-read you already liked is not suddenly full of rain.
3. Do you want a small set of bundled beds later, or will you always bring your own files?
