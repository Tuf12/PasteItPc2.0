# 11 — Project tree

**Status.** The library is a flat list of documents. Each document has its own text, roster file, mp3, and timeline. This spec groups that into a project a book can live in. Render and cache stay per scene, which is the unit that already matches “don’t re-speak the chapter.”

## Shape

```
Project
  Chapter
    Scene
```

A project has a title, an author string, cover art (one image), the shared roster, and the shared pronunciation table. A chapter has a title and an order. A scene has the draft, the rendered audio, and the timeline. Order is explicit, not alphabetical, so you can move a scene without renaming it.

Act is not a level yet. A chapter can be named “Act II — The Harbor” if you want that on the page. Adding Act as a real folder is a later change and would not change how a scene renders.

## What is shared, and what is not

| Shared by the project | Owned by the scene |
| --- | --- |
| Roster | Draft text |
| Pronunciation table | Rendered audio and timeline |
| Cover, title, author | Ambient bed and its duck setting |
| | Which chapter it sits in |

Moving a scene between chapters does not re-speak it. Renaming a character on the project roster updates every scene’s cast and marks that character’s lines stale everywhere. That is the point of one roster.

Each tagged name has its own voice, in every scene. `[Sarah]:` is Sarah’s voice and `[Miller]:` is Miller’s. What the first version does not add is a hidden per-scene switch on one card, such as “use Sarah’s normal voice everywhere, except telephone her in chapter 4.” When the same person must sound different for a stretch, you give that stretch its own tag and its own saved voice: `[Sarah]:` and `[Sarah on the phone]:`.

## Import

You can still open a single `.txt`, `.md`, or `.fountain` file. Import creates a project with one chapter and one scene, and the text in that scene. Pasting onto an empty scene stays the fast path. The flat library you have now maps to “one project, one chapter, one scene” per existing document, so old files are not a special case.

## Screen

Write mode’s left column is the tree. The scene you are in is the editor. Adding a chapter or a scene is a button at the bottom of the tree. Dragging reorders.

On the phone the tree is a drawer. The editor is the screen.

## What this unlocks

Chapter marks in the player and chapter markers in an `.m4b` are the chapter list plus each scene’s duration, summed. See [06-media-player.md](06-media-player.md) and [12-audiobook-export.md](12-audiobook-export.md). Without this tree, an audiobook export has nothing honest to mark.

## Libraries

No new library. The tree is rows in the studio’s own store (SQLite or a directory of JSON next to the existing `~/.local/share/pasteit` library). Pick SQLite when we build it, because order, rename, and “which scenes use this character” are queries. The current library is files. A one-time import reads those files into the tree.
