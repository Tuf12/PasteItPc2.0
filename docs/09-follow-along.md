# 09 — Follow-along

**Status.** `pasteit/timeline.py` builds a sentence timeline from each chunk’s WAV duration plus the gap in front of it. The web studio can highlight the active segment and scroll it in a teleprompter view. There are no word-level times. This spec makes sentence follow-along the feature, and leaves word karaoke as a later pass that must not put another model on the GPU.

## What you do

You press play. The line being spoken is marked in the script, and the editor scrolls to keep it in view. You click a line, or a mark on the scrub bar, and playback jumps to the start of that line.

On a phone, a long-press on a line seeks there. Alt-click is the desktop shortcut.

## Where the times come from

Each cached line has a duration. The stitcher already knows the gap it inserted. The timeline is the running sum: start, end, speaker, text, and the character range of that line in the scene. That is enough to highlight a line and to seek within a few tens of milliseconds, which is the tolerance that matters for a table-read.

The times are rebuilt when the scene is re-stitched. A cache hit still gets a new timeline entry if the gap in front of it changed. No model is loaded to rebuild times.

Word-level highlighting is not part of the first version. It needs a forced aligner. The honest options are a small Whisper model or a dedicated aligner, both extra compute. A line highlight is what you need to follow a draft. Word karaoke can be added later, on CPU, and only while the GPU seat is free. It will not load onto the 5060 Ti beside Kokoro, Vox, or Chatterbox, and it will not block a render.

## Screen

Listen mode turns the highlight and the auto-scroll on. Write mode can show the same highlight while you play, without stealing the cursor if you are typing. If you type during playback, scrolling follows the audio only when the caret is already on the active line. Otherwise the caret wins.

The active line uses the speaker’s roster color. The scrub bar’s line marks are the same timeline.

## Libraries

No new library for sentence follow-along. CodeMirror decorations paint the line. The times are the JSON timeline the API already serves at `/api/audio/timeline/{id}`.

## Review

1. Is sentence highlighting enough for the first version, with word karaoke deferred? Yes
2. While you are typing in Write mode, should playback keep scrolling the page? This spec says no, unless the caret is already on the line being spoken. No if i am typing the screen needs to stay focused where i am or if i am reading the screen needs to stay focused on where i am, we can have a scroll to where reader is at button that syncs the page to move with caret or whatever it is called.
