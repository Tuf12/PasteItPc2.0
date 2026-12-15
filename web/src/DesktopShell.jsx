// Desktop layout: project tree on the left, the manuscript in the
// center, cast as a drawer, player dock along the bottom. Write, Cast,
// and Listen are tabs over the same scene.
import { useEffect, useState } from "react";
import Cast from "./Cast.jsx";
import { Dock, ModeNav, ModelPill, SceneTitle } from "./chrome.jsx";
import Listen from "./Listen.jsx";
import ProjectTree from "./ProjectTree.jsx";
import ScriptEditor from "./ScriptEditor.jsx";
import VoiceStudio from "./VoiceStudio.jsx";
import { useSession } from "./session.jsx";

export default function DesktopShell() {
  const { studio, mode, setMode, script, incoming, renderScene, station, closeStation, bumpRoster } = useSession();
  const [castOpen, setCastOpen] = useState(false);

  useEffect(() => {
    if (!castOpen) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") setCastOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [castOpen]);

  return (
    <div className="flex h-full min-h-0 flex-col bg-studio-950 text-ink">
      <header className="flex items-center justify-between gap-4 border-b border-line px-4 py-3">
        <SceneTitle title={studio.scene_title} />
        <div className="flex shrink-0 items-center gap-2">
          <button
            type="button"
            aria-expanded={castOpen}
            onClick={() => setCastOpen((open) => !open)}
            className={`rounded-full border px-3 py-1 text-xs ${
              castOpen ? "border-accent text-ink" : "border-line text-muted"
            }`}
          >
            {castOpen ? "Hide cast" : "Show cast"}
          </button>
          <button
            type="button"
            disabled={!studio.scene_id}
            onClick={() => renderScene()}
            className="rounded-full border border-line px-3 py-1 text-xs text-muted disabled:opacity-40"
          >
            Render
          </button>
          <ModelPill studio={studio} />
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        <aside aria-label="Project" className="flex w-56 shrink-0 flex-col border-r border-line bg-studio-900">
          <ProjectTree />
        </aside>

        <div className="flex min-w-0 flex-1 flex-col">
          <ModeNav mode={mode} onMode={setMode} layout="tabs" />
          <Manuscript
            mode={mode}
            script={script}
            incoming={incoming}
            pulseLine={studio.rendering_scene === script?.scene_id ? studio.rendering_line : null}
          />
        </div>

        {castOpen ? (
          <aside aria-label="Cast" className="flex w-72 shrink-0 flex-col border-l border-line bg-studio-900">
            <h2 className="px-4 pt-3 text-xs font-medium tracking-wide text-faint">Cast</h2>
            <Cast projectId={studio.project_id} />
          </aside>
        ) : null}
      </div>

      <Dock />
    </div>
  );
}

function Manuscript({ mode, script, incoming, pulseLine }) {
  const { studio, station } = useSession();
  if (mode === "cast") {
    return (
      <main className="min-h-0 flex-1 overflow-auto">
        <Cast projectId={studio.project_id} />
      </main>
    );
  }
  if (mode === "voices") {
    return (
      <main className="min-h-0 flex-1 overflow-auto">
        <VoiceStudio initialCharacter={station || ""} initialTab={station ? "station" : "playground"} />
      </main>
    );
  }
  if (!script) {
    return (
      <main className="flex min-h-0 flex-1 items-center justify-center px-6">
        <p className="text-center text-sm text-muted">Open a scene from the project tree.</p>
      </main>
    );
  }
  return (
    <>
      {mode === "listen" ? <Listen /> : null}
      <ScriptEditor
        key={script.scene_id}
        sceneId={script.scene_id}
        pulseLine={pulseLine}
        projectId={script.project_id}
        initialDraft={script.draft}
        initialRevision={script.revision}
        incoming={incoming}
      />
    </>
  );
}
