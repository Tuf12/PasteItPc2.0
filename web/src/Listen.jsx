// Listen mode: the bed under this scene, chapter playback, and export.
// Ducking is how far the bed drops while someone is talking.
import { useEffect, useId, useState } from "react";
import { send, sendFile } from "./api.js";
import { useSession } from "./session.jsx";

export default function Listen() {
  const { script, studio, assembly, playScope, exportNote } = useSession();
  const [duck, setDuck] = useState(script?.duck_db ?? 6);
  const [release, setRelease] = useState(script?.duck_release_ms ?? 200);
  const [scope, setScope] = useState("scene");
  const [format, setFormat] = useState("m4b");
  const [bedOn, setBedOn] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    setDuck(script?.duck_db ?? 6);
    setRelease(script?.duck_release_ms ?? 200);
  }, [script?.scene_id, script?.duck_db, script?.duck_release_ms]);

  useEffect(() => {
    if (exportNote?.status === "done" && exportNote.url) {
      const link = document.createElement("a");
      link.href = exportNote.url;
      link.download = "";
      link.click();
    }
    if (exportNote?.status === "error") setMessage(exportNote.detail || "Export failed");
  }, [exportNote]);

  if (!script?.scene_id) {
    return <p className="px-4 py-2 text-sm text-muted">Open a scene to listen, mix a bed, or export.</p>;
  }

  async function saveDuck(nextDuck, nextRelease) {
    await send("POST", `/api/scenes/${script.scene_id}/bed`, {
      duck_db: nextDuck,
      duck_release_ms: nextRelease,
    });
  }

  async function attach(file) {
    setMessage("");
    try {
      await sendFile(`/api/scenes/${script.scene_id}/bed`, file);
      setMessage("Bed attached. The scene was not re-spoken.");
    } catch (err) {
      setMessage(err.message);
    }
  }

  async function startExport() {
    setMessage("Exporting");
    try {
      await send("POST", `/api/projects/${studio.project_id}/export`, {
        scope,
        format,
        scene_id: script.scene_id,
        chapter_id: script.chapter_id,
        include_bed: bedOn,
      });
    } catch (err) {
      setMessage(err.message);
    }
  }

  return (
    <section className="flex flex-col gap-3 border-b border-line px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" onClick={() => playScope("chapter")} className="rounded-md border border-line px-2 py-1 text-xs">
          Play chapter
        </button>
        <button type="button" onClick={() => playScope("project")} className="rounded-md border border-line px-2 py-1 text-xs">
          Play book
        </button>
        {assembly ? <span className="text-xs text-faint">Playing the {assembly.kind}</span> : null}
      </div>
      <div className="flex flex-wrap items-end gap-3">
        <label className="text-xs text-faint">
          Bed
          <input
            type="file"
            accept=".wav,.mp3,audio/wav,audio/mpeg"
            className="mt-1 block text-xs"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) attach(file);
            }}
          />
        </label>
        <label className="text-xs text-faint">
          Duck {duck} dB
          <input
            type="range"
            min="0"
            max="24"
            step="1"
            value={duck}
            aria-label="Duck"
            onChange={(event) => {
              const value = Number(event.target.value);
              setDuck(value);
              saveDuck(value, release).catch((err) => setMessage(err.message));
            }}
            className="block w-32"
          />
        </label>
        <label className="text-xs text-faint">
          Return {release} ms
          <input
            type="range"
            min="20"
            max="2000"
            step="10"
            value={release}
            aria-label="Bed return"
            onChange={(event) => {
              const value = Number(event.target.value);
              setRelease(value);
              saveDuck(duck, value).catch((err) => setMessage(err.message));
            }}
            className="block w-32"
          />
        </label>
        {script.bed_url ? (
          <button
            type="button"
            className="text-xs text-muted"
            onClick={() => send("DELETE", `/api/scenes/${script.scene_id}/bed`).catch((err) => setMessage(err.message))}
          >
            Remove bed
          </button>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-xs text-faint">
          Scope
          <select value={scope} onChange={(event) => setScope(event.target.value)} aria-label="Export scope" className="ml-2 rounded-md border border-line bg-studio-900 px-1 py-1 text-ink">
            <option value="scene">This scene</option>
            <option value="chapter">This chapter</option>
            <option value="project">Project</option>
          </select>
        </label>
        <label className="text-xs text-faint">
          Format
          <select value={format} onChange={(event) => setFormat(event.target.value)} aria-label="Export format" className="ml-2 rounded-md border border-line bg-studio-900 px-1 py-1 text-ink">
            <option value="mp3">MP3</option>
            <option value="m4b">M4B</option>
          </select>
        </label>
        <label className="flex items-center gap-1 text-xs text-muted">
          <input type="checkbox" checked={bedOn} onChange={(event) => setBedOn(event.target.checked)} />
          Include bed
        </label>
        <button type="button" onClick={startExport} className="rounded-md border border-line px-2 py-1 text-xs">
          Export
        </button>
      </div>
      <div className="flex flex-wrap gap-2">
        <CacheButton
          label="Empty previews"
          hint="Removes speak previews and unsaved cloning takes. Saved voices and scene audio stay."
          onClick={() => send("POST", "/api/previews/empty").then((body) => setMessage(`Removed ${body.removed} previews`))}
        />
        <CacheButton
          label="Delete unused line audio"
          hint="Removes line audio no scene still uses, such as an old wording or an old voice. Lines the book still uses stay."
          onClick={() => send("POST", `/api/projects/${studio.project_id}/lines/unused`).then((body) => setMessage(`Removed ${body.removed} unused lines`))}
        />
        <CacheButton
          label="Re-speak this project"
          hint="Clears this project's spoken lines so the next render speaks them again. The text, saved voices, and last stitched files stay until that render replaces them."
          onClick={() => send("POST", `/api/projects/${studio.project_id}/lines/clear`).then((body) => setMessage(`Cleared ${body.removed} lines for a re-speak`))}
        />
      </div>
      {message ? <p className="text-xs text-muted">{message}</p> : null}
    </section>
  );
}

function CacheButton({ label, hint, onClick }) {
  const tipId = useId();
  return (
    <span className="group relative inline-flex">
      <button
        type="button"
        aria-describedby={tipId}
        onClick={onClick}
        className="cursor-pointer rounded-md border border-line bg-studio-800 px-2.5 py-1.5 text-xs text-ink shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] hover:border-accent hover:brightness-110 active:translate-y-px active:brightness-95"
      >
        {label}
      </button>
      <span
        id={tipId}
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-0 z-30 mb-2 w-64 rounded-md border border-line bg-studio-900 px-2.5 py-2 text-left text-[11px] leading-snug text-muted opacity-0 shadow-lg transition-opacity delay-150 group-hover:opacity-100 group-focus-within:opacity-100"
      >
        {hint}
        <span aria-hidden="true" className="absolute -bottom-1 left-4 size-2 rotate-45 border-b border-r border-line bg-studio-900" />
      </span>
    </span>
  );
}
