# 12 — Audiobook export

**Status.** A finished document can be written as one MP3 (`-c:a libmp3lame -q:a 2` in `stitch_segments`). There is no `.m4b`, no chapter marker, and no cover. This spec adds both exports from the project tree. The MP3 path stays.

## What you do

In Listen mode you choose Export. You pick the scope: this scene, this chapter, or the whole project. You pick MP3 or M4B. You choose whether the ambient bed is in the mix (default off). The file is written on this PC and the browser downloads it.

## MP3

One file, stereo or mono matched to the mix. Speech is mono. A bed can be stereo if the file you supplied is stereo. Encoding stays high-quality VBR, the current `libmp3lame -q:a 2`. ID3 tags: title, author, chapter name if the scope is a chapter. No chapter cue sheet inside the MP3 in the first version. If you need chapters, use M4B.

## M4B

An `.m4b` file is AAC in an MPEG-4 container, with a chapter list and a cover image, which is what Apple Books and most audiobook players read.

- Speech and optional bed are mixed first to 48 kHz.
- AAC via ffmpeg’s `aac` encoder, **mono, 96 kbps**, when there is no bed. With a stereo bed, stereo AAC at 128 kbps. 96 kbps mono is the usual spoken-word rate and keeps a novel a reasonable size.
- Chapters are the project’s chapters. Each marker’s time is the sum of the scene durations inside that chapter, including the gaps already in those scenes. A scene is not its own chapter unless you make it one.
- Title, author, and album (the project title) are metadata. The cover image on the project is attached as the cover art.
- The file extension is `.m4b` even though the container is the same family as `.m4a`. Players use the extension to treat it as a book.

ffmpeg 6.1.1 can write the chapter metadata and the attached cover. No PHP `m4b-tool`, no extra packager. We verify one exported file in a player you actually use (Apple Books, or VLC if the phone is the test) before calling the feature done. That check is a listen: chapter skip lands on the right scene, cover shows, the file opens.

## What export does not do

- It does not re-speak cached lines.
- It does not upload the book anywhere.
- It does not build an Audible-store package (ACX has its own loudness and RMS rules). The loudness target inside the app stays the one in [04-voice-manipulator.md](04-voice-manipulator.md) (−20 LUFS, −1.5 dBTP). If you later want an ACX pass, that is a separate preset, not the default.

## Libraries

ffmpeg 6.1.1, already installed: `libmp3lame`, `aac`, metadata, cover art. Confirmed filters for the mix are in [04-voice-manipulator.md](04-voice-manipulator.md) and [10-ambient-foley.md](10-ambient-foley.md).

## Review

1. Are 96 kbps mono (speech) and 128 kbps stereo (with a bed) the right encode?
2. Should chapters in the M4B be the project’s chapters, not individual scenes? This spec says yes.
3. Which player should we treat as the acceptance check, Apple Books or VLC?
