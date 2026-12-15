// CodeMirror manuscript. The gutter dot is the speaker color: hollow
// until that line is cached, filled once it is, pulsing while it renders.
// Saves are debounced and carry the revision token from the last write.
import { useEffect, useRef, useState } from "react";
import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { indentOnInput } from "@codemirror/language";
import { Compartment, EditorState, StateEffect, StateField } from "@codemirror/state";
import { Decoration, EditorView, GutterMarker, gutter, keymap, lineNumbers } from "@codemirror/view";
import { send } from "./api.js";
import { useSession } from "./session.jsx";

class SpeakerMarker extends GutterMarker {
  constructor(color, cache) {
    super();
    this.color = color;
    this.cache = cache || "hollow";
  }

  eq(other) {
    return other instanceof SpeakerMarker && other.color === this.color && other.cache === this.cache;
  }

  toDOM() {
    const mark = document.createElement("span");
    mark.className = `cm-speaker-mark cm-cache-${this.cache}`;
    if (this.cache === "hollow") {
      mark.style.border = `1px solid ${this.color}`;
      mark.style.background = "transparent";
    } else {
      mark.style.background = this.color;
    }
    return mark;
  }
}

function speakerGutter(colorByLine) {
  return gutter({
    class: "cm-speaker-gutter",
    lineMarker(_view, line) {
      const mark = colorByLine.get(line.number);
      return mark ? new SpeakerMarker(mark.color, mark.cache) : null;
    },
    initialSpacer: () => new SpeakerMarker("transparent", "hollow"),
  });
}

const setActiveLine = StateEffect.define();
const activeLineField = StateField.define({
  create() {
    return Decoration.none;
  },
  update(value, transaction) {
    let next = value.map(transaction.changes);
    for (const effect of transaction.effects) {
      if (effect.is(setActiveLine)) next = effect.value;
    }
    return next;
  },
  provide: (field) => EditorView.decorations.from(field),
});

function lineDecoration(view, lineNumber, color) {
  if (!lineNumber || lineNumber < 1 || lineNumber > view.state.doc.lines) return Decoration.none;
  const line = view.state.doc.line(lineNumber);
  return Decoration.set([
    Decoration.line({
      attributes: { style: `background-color: ${color}33` },
    }).range(line.from),
  ]);
}

const studioTheme = EditorView.theme({
  "&": { height: "100%", backgroundColor: "transparent", color: "#eceae4" },
  ".cm-scroller": { fontFamily: "ui-monospace, monospace", lineHeight: "1.55" },
  ".cm-content": { caretColor: "#d4b483", padding: "12px 0" },
  ".cm-gutters": { backgroundColor: "#1c1f27", color: "#6e6a62", border: "none" },
  ".cm-activeLineGutter": { backgroundColor: "#262a34" },
  ".cm-speaker-gutter": { width: "10px" },
  ".cm-speaker-mark": { display: "inline-block", width: "4px", height: "1em", borderRadius: "2px", boxSizing: "border-box" },
  ".cm-cache-pulsing": { animation: "pasteit-pulse 1s ease-in-out infinite" },
});

export default function ScriptEditor({ sceneId, projectId, initialDraft, initialRevision, incoming, pulseLine }) {
  const host = useRef(null);
  const viewRef = useRef(null);
  const revisionRef = useRef(initialRevision);
  const lastSavedDraftRef = useRef(initialDraft);
  const dirtyRef = useRef(false);
  const applyingRef = useRef(false);
  const [conflict, setConflict] = useState(false);
  const [saveStatus, setSaveStatus] = useState("saved");
  const [wordCount, setWordCount] = useState(() => (initialDraft || "").trim().split(/\s+/).filter(Boolean).length);
  const [proposal, setProposal] = useState(null);
  const proposalRef = useRef(null);
  const pulseRef = useRef(pulseLine);
  const refreshMarks = useRef(() => {});
  const seekRef = useRef(() => {});
  const seenJump = useRef(0);
  const session = useSession();
  const { playhead, follow, jumpToken, seekToLine, script: liveScript, speakSelection, stopPreview, studio } = session;
  const [pill, setPill] = useState(null);
  const showPillRef = useRef(() => {});
  const speakRef = useRef(speakSelection);
  const loopRef = useRef(false);
  const spokenRef = useRef("");
  const loopTimer = useRef(0);
  showPillRef.current = (picked, x, y) => setPill({ ...picked, x, y });
  speakRef.current = speakSelection;
  seekRef.current = seekToLine;
  const timeline = liveScript?.scene_id === sceneId ? liveScript.timeline : null;
  const roles = liveScript?.scene_id === sceneId ? liveScript.roles || [] : [];
  const activeLine = lineAtTime(timeline, playhead);
  useEffect(() => {
    pulseRef.current = pulseLine;
    refreshMarks.current();
  }, [pulseLine]);
  useEffect(() => {
    const gutterSlot = new Compartment();
    const saveTimer = { id: 0 };
    const parseTimer = { id: 0 };
    let saveChain = Promise.resolve();

    function scheduleParse() {
      window.clearTimeout(parseTimer.id);
      parseTimer.id = window.setTimeout(() => {
        const text = view.state.doc.toString();
        send("POST", "/api/parse", { text, project_id: projectId })
          .then((body) => {
            const next = new Map();
            for (const row of body.lines || []) {
              if (!row.color) continue;
              const cache = pulseRef.current === row.line ? "pulsing" : row.cache || "hollow";
              next.set(row.line, { color: row.color, cache });
            }
            view.dispatch({
              effects: gutterSlot.reconfigure(speakerGutter(next)),
            });
          })
          .catch(() => {});
      }, 200);
    }

    function scheduleSave() {
      // 400 ms after the last keystroke. Saves are chained so a slow
      // write cannot be overtaken by the next one.
      window.clearTimeout(saveTimer.id);
      saveTimer.id = window.setTimeout(() => {
        const text = view.state.doc.toString();
        saveChain = saveChain.then(() => save(text)).catch(() => {});
      }, 400);
    }

    async function save(text) {
      setSaveStatus("saving");
      try {
        const result = await send("POST", `/api/scenes/${sceneId}/write`, {
          draft: text,
          revision: revisionRef.current,
        });
        revisionRef.current = result.revision;
        lastSavedDraftRef.current = text;
        setConflict(false);
        setSaveStatus("saved");
        if (view.state.doc.toString() === text) dirtyRef.current = false;
        else scheduleSave();
      } catch (error) {
        if (error.status === 409 && error.payload?.revision) {
          // Another writer landed first. Take their token and save again.
          revisionRef.current = error.payload.revision;
          scheduleSave();
          return;
        }
        setSaveStatus("conflict");
      }
    }

    const view = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: initialDraft,
        extensions: [
          history(),
          lineNumbers(),
          indentOnInput(),
          keymap.of([...defaultKeymap, ...historyKeymap]),
          studioTheme,
          gutterSlot.of(speakerGutter(new Map())),
          activeLineField,
          EditorView.lineWrapping,
          EditorView.domEventHandlers({
            click(event, view) {
              if (!event.altKey) return false;
              seekPointer(view, event.clientX, event.clientY, seekRef);
              event.preventDefault();
              return true;
            },
            touchstart(event, view) {
              const touch = event.changedTouches?.[0];
              if (!touch) return false;
              const timer = window.setTimeout(() => {
                const picked = currentSelection(view);
                if (picked) {
                  showPillRef.current(picked, touch.clientX, touch.clientY);
                  return;
                }
                seekPointer(view, touch.clientX, touch.clientY, seekRef);
              }, 500);
              view.dom.dataset.pressTimer = String(timer);
              return false;
            },
            touchend(_event, view) {
              window.clearTimeout(Number(view.dom.dataset.pressTimer || 0));
              return false;
            },
            touchmove(_event, view) {
              window.clearTimeout(Number(view.dom.dataset.pressTimer || 0));
              return false;
            },
            contextmenu(event, view) {
              const picked = currentSelection(view);
              if (!picked) return false;
              event.preventDefault();
              showPillRef.current(picked, event.clientX, event.clientY);
              return true;
            },
          }),
          EditorView.updateListener.of((update) => {
            if (!update.docChanged) return;
            const text = update.state.doc.toString();
            setWordCount(text.trim().split(/\s+/).filter(Boolean).length);
            if (applyingRef.current) {
              scheduleParse();
              return;
            }
            dirtyRef.current = true;
            setSaveStatus("unsaved");
            if (proposalRef.current) {
              proposalRef.current = null;
              setProposal(null);
              setConflict(true);
            } else {
              setConflict(false);
            }
            scheduleSave();
            scheduleParse();
            if (loopRef.current) {
              window.clearTimeout(loopTimer.current);
              loopTimer.current = window.setTimeout(() => {
                const picked = currentSelection(view);
                if (!picked || picked.text === spokenRef.current) return;
                spokenRef.current = picked.text;
                speakRef.current(picked.text, picked.line, true);
              }, 400);
            }
          }),
        ],
      }),
    });
    viewRef.current = view;
    refreshMarks.current = scheduleParse;
    scheduleParse();

    return () => {
      window.clearTimeout(saveTimer.id);
      window.clearTimeout(parseTimer.id);
      view.destroy();
      viewRef.current = null;
    };
  }, [sceneId, projectId]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view || !incoming || incoming.scene_id !== sceneId) return;
    if (incoming.revision === revisionRef.current) {
      proposalRef.current = null;
      setProposal(null);
      return;
    }
    if (view.state.doc.toString() === incoming.draft || lastSavedDraftRef.current === incoming.draft) {
      revisionRef.current = incoming.revision;
      dirtyRef.current = false;
      proposalRef.current = null;
      setProposal(null);
      setConflict(false);
      return;
    }
    if (dirtyRef.current) {
      setConflict(true);
      return;
    }
    const next = {
      draft: incoming.draft,
      revision: incoming.revision,
      previousRevision: revisionRef.current,
      previousDraft: view.state.doc.toString(),
    };
    proposalRef.current = next;
    setProposal(next);
  }, [incoming, sceneId]);

  function keepProposal() {
    const view = viewRef.current;
    const pending = proposalRef.current;
    if (!view || !pending) return;
    applyingRef.current = true;
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: pending.draft },
    });
    applyingRef.current = false;
    revisionRef.current = pending.revision;
    dirtyRef.current = false;
    proposalRef.current = null;
    setProposal(null);
    setConflict(false);
  }

  async function revertProposal() {
    const pending = proposalRef.current;
    if (!pending) return;
    try {
      await send("POST", `/api/scenes/${sceneId}/revert`, { revision: pending.previousRevision });
    } catch {
      setConflict(true);
    }
  }

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const color = roles.find((row) => row.line === activeLine)?.color || "#d4b483";
    const effects = [setActiveLine.of(lineDecoration(view, activeLine, color))];
    const jumped = jumpToken !== seenJump.current;
    seenJump.current = jumpToken;
    const followScroll = follow && activeLine && !dirtyRef.current;
    if ((jumped && jumpToken > 0) || followScroll) {
      const lineNo = activeLine;
      if (lineNo && lineNo >= 1 && lineNo <= view.state.doc.lines) {
        effects.push(EditorView.scrollIntoView(view.state.doc.line(lineNo).from, { y: "center" }));
      }
    }
    view.dispatch({ effects });
  }, [activeLine, follow, jumpToken, roles]);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={host} className="min-h-0 flex-1 overflow-hidden" />
      {pill ? (
        <div
          className="fixed z-30 flex gap-1 rounded-full border border-line bg-studio-900 p-1 shadow-lg"
          style={{ left: pill.x, top: pill.y }}
        >
          <button
            type="button"
            className="rounded-full px-3 py-1 text-xs text-ink"
            onClick={() => {
              loopRef.current = false;
              spokenRef.current = pill.text;
              speakSelection(pill.text, pill.line, false);
              setPill(null);
            }}
          >
            {studio.switching ? `switching to ${studio.switching}` : "Speak"}
          </button>
          <button
            type="button"
            className="rounded-full px-3 py-1 text-xs text-ink"
            onClick={() => {
              loopRef.current = true;
              spokenRef.current = pill.text;
              speakSelection(pill.text, pill.line, true);
              setPill(null);
            }}
          >
            Loop
          </button>
          <button
            type="button"
            className="rounded-full px-3 py-1 text-xs text-muted"
            onClick={() => {
              loopRef.current = false;
              stopPreview();
              setPill(null);
            }}
          >
            Stop
          </button>
        </div>
      ) : null}
      {proposal ? (
        <div className="border-t border-line px-4 py-2 text-xs text-muted">
          <p>This scene was edited elsewhere.</p>
          <pre className="mt-2 max-h-32 overflow-auto whitespace-pre-wrap font-mono text-[11px]">
            {shortDiff(proposal.previousDraft, proposal.draft).join("\n")}
          </pre>
          <div className="mt-2 flex gap-2">
            <button type="button" className="rounded-full bg-accent px-3 py-1 text-[#1c1f27]" onClick={keepProposal}>
              Keep
            </button>
            <button type="button" className="rounded-full px-3 py-1" onClick={revertProposal}>
              Revert
            </button>
          </div>
        </div>
      ) : null}
      {conflict ? (
        <p className="border-t border-line px-4 py-2 text-xs text-muted">
          This scene changed somewhere else. Your typing is still here. Undo with Ctrl+Z, or reload the scene from the tree.
        </p>
      ) : null}
      <div className="flex items-center justify-between border-t border-line/60 px-4 py-1.5 text-[11px] text-muted">
        <span>{wordCount} {wordCount === 1 ? "word" : "words"}</span>
        <span>
          {conflict ? (
            <span className="font-medium text-accent">Sync conflict</span>
          ) : saveStatus === "saving" ? (
            <span className="text-accent animate-pulse">Saving…</span>
          ) : saveStatus === "unsaved" ? (
            <span>Unsaved</span>
          ) : (
            <span className="text-faint">Saved</span>
          )}
        </span>
      </div>
    </div>
  );
}

function shortDiff(before, after) {
  const previous = String(before || "").split("\n");
  const next = String(after || "").split("\n");
  const lines = [];
  const count = Math.max(previous.length, next.length);
  for (let index = 0; index < count && lines.length < 8; index += 1) {
    const left = previous[index];
    const right = next[index];
    if (left === right) continue;
    if (left !== undefined) lines.push(`- ${left}`);
    if (right !== undefined && lines.length < 8) lines.push(`+ ${right}`);
  }
  return lines;
}

function currentSelection(view) {
  const range = view.state.selection.main;
  if (range.empty) return null;
  const text = view.state.sliceDoc(range.from, range.to).trim();
  if (!text) return null;
  return { text, line: view.state.doc.lineAt(range.from).number };
}

function lineAtTime(timeline, time) {
  const segments = timeline?.segments || [];
  const hit = segments.find((segment) => time >= (segment.start || 0) && time < (segment.end || 0));
  return hit?.line || null;
}

function seekPointer(view, x, y, seekRef) {
  const pos = view.posAtCoords({ x, y });
  if (pos == null) return;
  seekRef.current(view.state.doc.lineAt(pos).number);
}
