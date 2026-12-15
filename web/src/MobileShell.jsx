// Phone layout of the same session. The project tree is a drawer.
// Write, Cast, and Listen sit in a bottom bar above the safe area.
import { useEffect, useState } from "react";
import { Menu, X } from "lucide-react";
import Cast from "./Cast.jsx";
import { Dock, ModeNav, ModelPill, SceneTitle } from "./chrome.jsx";
import Listen from "./Listen.jsx";
import ProjectTree from "./ProjectTree.jsx";
import ScriptEditor from "./ScriptEditor.jsx";
import VoiceStudio from "./VoiceStudio.jsx";
import { useSession } from "./session.jsx";

export default function MobileShell() {
  const { studio, mode, setMode, script, incoming, renderScene, station, closeStation, bumpRoster } = useSession();
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    if (!drawerOpen) return undefined;
    const onKey = (event) => {
      if (event.key === "Escape") setDrawerOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  return (
    <div className="flex h-full min-h-0 flex-col bg-studio-950 text-ink">
      <header className="flex flex-col gap-2 border-b border-line px-4 py-3">
        <div className="flex min-w-0 items-center gap-3">
          <button
            type="button"
            aria-expanded={drawerOpen}
            aria-label="Project tree"
            onClick={() => setDrawerOpen(true)}
            className="shrink-0 rounded-md border border-line p-1.5 text-muted"
          >
            <Menu size={16} />
          </button>
          <SceneTitle title={studio.scene_title} />
        </div>
        <div className="flex items-center gap-2">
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

      {mode === "cast" ? (
        <main className="min-h-0 flex-1 overflow-auto">
          <Cast projectId={studio.project_id} />
        </main>
      ) : mode === "voices" ? (
        <main className="min-h-0 flex-1 overflow-auto">
          <VoiceStudio initialCharacter={station || ""} initialTab={station ? "station" : "playground"} />
        </main>
      ) : script ? (
        <>
          {mode === "listen" ? <Listen /> : null}
          <ScriptEditor
          key={script.scene_id}
          sceneId={script.scene_id}
          pulseLine={studio.rendering_scene === script.scene_id ? studio.rendering_line : null}
          projectId={script.project_id}
          initialDraft={script.draft}
          initialRevision={script.revision}
          incoming={incoming}
        />
        </>
      ) : (
        <main className="flex min-h-0 flex-1 items-center justify-center px-6">
          <p className="text-center text-sm text-muted">Open a scene from the project tree.</p>
        </main>
      )}
      <Dock />
      <ModeNav mode={mode} onMode={setMode} layout="bottom" />

      {drawerOpen ? (
        <div className="fixed inset-0 z-20">
          <button
            type="button"
            aria-label="Close project tree"
            className="absolute inset-0 bg-black/50"
            onClick={() => setDrawerOpen(false)}
          />
          <aside
            role="dialog"
            aria-label="Project"
            className="relative flex h-full w-72 max-w-[85vw] flex-col bg-studio-900"
          >
            <div className="flex items-center justify-between border-b border-line px-4 py-3">
              <h2 className="text-xs font-medium tracking-wide text-faint">Project</h2>
              <button
                type="button"
                aria-label="Close"
                onClick={() => setDrawerOpen(false)}
                className="rounded-md border border-line p-1.5 text-muted"
              >
                <X size={16} />
              </button>
            </div>
            <ProjectTree onPick={() => setDrawerOpen(false)} />
          </aside>
        </div>
      ) : null}
    </div>
  );
}
