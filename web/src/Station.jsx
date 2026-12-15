import { useEffect, useRef, useState } from "react";
import { getJSON, send, sendFile } from "./api.js";
import { useSession } from "./session.jsx";

const CLONE_ENGINES = [
  { id: "chatterbox", label: "Chatterbox" },
  { id: "voxcpm2", label: "Vox" },
];

const SPACES = [
  "dry",
  "hallway",
  "cave",
  "open air",
  "telephone",
  "radio",
  "inner thought",
  "cathedral",
  "megaphone",
  "robot",
  "submerged",
  "next door",
];

export default function Station({ projectId, character, desk, onClose, onSaved }) {
  const { playClip, releaseClip, takeNote, studio } = useSession();
  const [take, setTake] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [recording, setRecording] = useState(false);
  const [cloneEngine, setCloneEngine] = useState("chatterbox");
  const [catalogEngine, setCatalogEngine] = useState("kokoro");
  const [catalogVoice, setCatalogVoice] = useState("af_bella");
  const [catalogText, setCatalogText] = useState("");
  const [allCatalog, setAllCatalog] = useState({ kokoro: [], voxcpm2: [], chatterbox: [] });
  const [playingKind, setPlayingKind] = useState(null); // "source" | "preview" | "clone" | null
  const localAudioRef = useRef(null);
  const recorder = useRef(null);
  const wave = useRef(null);
  const waveHost = useRef(null);
  const trimTimer = useRef(0);
  const shapeTimer = useRef(0);

  useEffect(() => () => releaseClip(), [releaseClip]);

  useEffect(() => {
    getJSON("/api/speech/voices")
      .then((data) => {
        if (data.voices) setAllCatalog(data.voices);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!takeNote) return;
    if (takeNote.status === "error") {
      setError(takeNote.detail || "The take failed");
      setBusy("");
      return;
    }
    if (takeNote.take) {
      setTake(takeNote.take);
      setError("");
      setBusy("");
      if (takeNote.status === "tested") playClip(takeNote.take.clone_url, false);
    }
  }, [takeNote, playClip]);

  useEffect(() => {
    if (!desk || !take?.source_url || !waveHost.current) return undefined;
    let dead = false;
    let surfer;
    const host = waveHost.current;
    (async () => {
      const [{ default: WaveSurfer }, { default: Regions }] = await Promise.all([
        import("wavesurfer.js"),
        import("wavesurfer.js/dist/plugins/regions.esm.js"),
      ]);
      if (dead) return;
      surfer = WaveSurfer.create({
        container: host,
        url: take.source_url,
        height: 72,
        interact: true,
        cursorWidth: 1,
        waveColor: "#9b978e",
        progressColor: "#d4b483",
      });
      const regions = surfer.registerPlugin(Regions.create());
      surfer.setVolume(0);
      wave.current = surfer;
      surfer.on("ready", () => {
        regions.addRegion({
          start: take.start || 0,
          end: take.end || surfer.getDuration(),
          color: "rgba(212, 180, 131, 0.2)",
          drag: true,
          resize: true,
        });
      });
      regions.on("region-updated", (region) => {
        window.clearTimeout(trimTimer.current);
        trimTimer.current = window.setTimeout(() => {
          send("POST", `/api/takes/${take.id}/trim`, { start: region.start, end: region.end })
            .then((next) => setTake(next))
            .catch((err) => setError(err.message));
        }, 200);
      });
    })().catch((err) => setError(err.message));
    return () => {
      dead = true;
      surfer?.destroy();
      wave.current = null;
    };
  }, [desk, take?.id, take?.source_url]);

  async function upload(file) {
    setError("");
    setBusy("Reading the take");
    try {
      const next = await sendFile(
        `/api/projects/${projectId}/characters/${encodeURIComponent(character)}/takes/file`,
        file,
      );
      setTake(next);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  async function toggleRecord() {
    if (recorder.current) {
      recorder.current.stop();
      recorder.current = null;
      setRecording(false);
      return;
    }
    setError("");
    try {
      if (!window.isSecureContext) {
        throw new Error(
          `Blocked: page is not a secure context (${window.location.protocol}//${window.location.host}). Open the Studio via http://127.0.0.1:8000/ (not a LAN IP / file://).`
        );
      }
      if (!navigator.mediaDevices?.getUserMedia) {
        throw new Error(
          `Microphone API unavailable (mediaDevices is ${String(navigator.mediaDevices)}). Use Chrome/Brave over http://127.0.0.1:8000/ with mic permission Allowed, then reload. Upload a WAV works without any mic.`
        );
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const media = new MediaRecorder(stream);
      const chunks = [];
      media.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      media.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        const blob = new Blob(chunks, { type: media.mimeType || "audio/webm" });
        upload(new File([blob], "microphone.webm", { type: blob.type }));
      };
      recorder.current = media;
      media.start();
      setRecording(true);
    } catch (err) {
      const name = err?.name ? `${err.name}: ` : "";
      setError("Microphone access failed: " + name + err.message);
    }
  }

  function togglePlay(kind, url) {
    if (!url || !localAudioRef.current) return;
    if (playingKind === kind) {
      localAudioRef.current.pause();
      setPlayingKind(null);
    } else {
      localAudioRef.current.src = url;
      localAudioRef.current.play().catch(() => {});
      setPlayingKind(kind);
    }
  }

  function speakCatalog() {
    setError("");
    setBusy(studio.switching ? `switching to ${studio.switching}` : "Speaking the catalog voice");
    send("POST", `/api/projects/${projectId}/characters/${encodeURIComponent(character)}/takes/catalog`, {
      engine: catalogEngine,
      voice_id: catalogVoice,
      text: catalogText || undefined,
    }).catch((err) => {
      setBusy("");
      setError(err.message);
    });
  }

  function scheduleShape(path, body) {
    window.clearTimeout(shapeTimer.current);
    shapeTimer.current = window.setTimeout(async () => {
      try {
        await send("POST", `/api/takes/${take.id}/${path}`, body);
        const preview = await send("POST", `/api/takes/${take.id}/preview`);
        setTake(preview);
        setError("");
        playClip(preview.preview_url, true);
      } catch (err) {
        setError(err.message);
      }
    }, 200);
  }

  async function cutSilence() {
    try {
      const next = await send("POST", `/api/takes/${take.id}/trim`, { silence: true });
      setTake(next);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }

  function runClone() {
    setError("");
    setBusy("Clone test");
    send("POST", `/api/takes/${take.id}/clone`, { engine: cloneEngine }).catch((err) => {
      setBusy("");
      setError(err.message);
    });
  }

  async function save() {
    try {
      await send("POST", `/api/takes/${take.id}/save`);
      onSaved();
      onClose();
    } catch (err) {
      setError(err.message);
    }
  }

  async function discard() {
    if (take) await send("DELETE", `/api/takes/${take.id}`).catch(() => {});
    onClose();
  }

  return (
    <div className="fixed inset-0 z-30 flex flex-col bg-studio-950">
      <header className="flex items-center justify-between border-b border-line px-4 py-3">
        <h2 className="text-sm font-medium">New voice · {character}</h2>
        <button type="button" onClick={discard} className="text-xs text-muted">
          Close
        </button>
      </header>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-auto px-4 py-4">
        <div
          className="flex flex-wrap gap-2"
          onDragOver={(event) => event.preventDefault()}
          onDrop={(event) => {
            event.preventDefault();
            const file = event.dataTransfer.files?.[0];
            if (file) upload(file);
          }}
        >
          <button type="button" onClick={toggleRecord} className="rounded-md border border-line px-3 py-2 text-sm">
            {recording ? "Stop" : "Record"}
          </button>
          <label className="rounded-md border border-line px-3 py-2 text-sm text-muted">
            Drop or choose a WAV or MP3
            <input
              type="file"
              accept=".wav,.mp3,audio/wav,audio/mpeg"
              className="sr-only"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) upload(file);
              }}
            />
          </label>
          <label className="text-xs text-faint">
            Catalog
            <span className="mt-1 flex gap-2">
              <select
                value={catalogEngine}
                onChange={(event) => {
                  const next = event.target.value;
                  setCatalogEngine(next);
                  setCatalogVoice(next === "kokoro" ? "af_bella" : next === "voxcpm2" ? "clear_narrator" : "builtin");
                }}
                aria-label="Catalog engine"
                className="rounded-md border border-line bg-studio-900 px-1 py-1"
              >
                <option value="kokoro">Kokoro</option>
                <option value="voxcpm2">Vox</option>
                <option value="chatterbox">Chatterbox</option>
              </select>
              <select
                value={catalogVoice}
                onChange={(event) => setCatalogVoice(event.target.value)}
                aria-label="Catalog voice"
                className="rounded-md border border-line bg-studio-900 px-2 py-1 text-xs"
              >
                {(allCatalog[catalogEngine] || []).map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
              <button type="button" onClick={speakCatalog} className="rounded-md border border-line px-2 py-1 text-xs">
                Speak
              </button>
            </span>
          </label>
        </div>
        <audio ref={localAudioRef} onEnded={() => setPlayingKind(null)} className="hidden" />
        {desk && take ? (
          <div className="flex flex-col gap-3">
            <div ref={waveHost} className="rounded-md border border-line bg-studio-900" />
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => togglePlay("source", take.source_url)}
                className="rounded-md border border-line px-2 py-1 text-xs text-ink"
              >
                {playingKind === "source" ? "Pause Source Take" : "Play Source Take"}
              </button>
              <button
                type="button"
                onClick={() => togglePlay("preview", take.preview_url)}
                className="rounded-md border border-accent px-2 py-1 text-xs text-ink font-medium"
              >
                {playingKind === "preview" ? "Pause Shaped Preview" : "Play Shaped Preview"}
              </button>
              <button type="button" onClick={cutSilence} className="text-xs text-muted">
                Cut head and tail silence
              </button>
            </div>
            <label className="text-xs text-faint">
              Pitch {take.pitch}
              <input
                type="range"
                min="-6"
                max="6"
                step="1"
                value={take.pitch}
                aria-label="Pitch"
                onChange={(event) => {
                  const semitones = Number(event.target.value);
                  setTake({ ...take, pitch: semitones, can_save: false });
                  scheduleShape("pitch", { semitones });
                }}
                className="w-full"
              />
            </label>
            <div className="flex items-center justify-between text-xs">
              <span className="text-faint">Formant Mode:</span>
              <button
                type="button"
                onClick={() => {
                  const next = !Boolean(take.formant ?? true);
                  setTake({ ...take, formant: next, can_save: false });
                  scheduleShape("formant", { formant: next });
                }}
                className="rounded border border-line bg-studio-900 px-2 py-0.5 text-xs text-ink"
              >
                {(take.formant ?? true) ? "Preserved (Natural Voice)" : "Shifted (Throat Size)"}
              </button>
            </div>
            <label className="text-xs text-faint">
              Pace {take.pace}
              <input
                type="range"
                min="0.8"
                max="1.3"
                step="0.05"
                value={take.pace}
                aria-label="Pace"
                onChange={(event) => {
                  const pace = Number(event.target.value);
                  setTake({ ...take, pace, can_save: false });
                  scheduleShape("pace", { pace });
                }}
                className="w-full"
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="text-xs text-faint">
                Warmth / Bass (180 Hz): {(take.bass || 0) > 0 ? `+${take.bass}` : take.bass || 0} dB
                <input
                  type="range"
                  min="-10"
                  max="10"
                  step="1"
                  value={take.bass || 0}
                  aria-label="Warmth"
                  onChange={(event) => {
                    const bass = Number(event.target.value);
                    setTake({ ...take, bass, can_save: false });
                    scheduleShape("bass", { bass });
                  }}
                  className="w-full"
                />
              </label>
              <label className="text-xs text-faint">
                Clarity / Treble (3.5 kHz): {(take.treble || 0) > 0 ? `+${take.treble}` : take.treble || 0} dB
                <input
                  type="range"
                  min="-10"
                  max="10"
                  step="1"
                  value={take.treble || 0}
                  aria-label="Clarity"
                  onChange={(event) => {
                    const treble = Number(event.target.value);
                    setTake({ ...take, treble, can_save: false });
                    scheduleShape("treble", { treble });
                  }}
                  className="w-full"
                />
              </label>
            </div>
            <label className="text-xs text-faint">
              Age Quiver / Flutter: {Math.round((take.quiver || 0) * 100)}%
              <input
                type="range"
                min="0"
                max="1"
                step="0.05"
                value={take.quiver || 0}
                aria-label="Quiver"
                onChange={(event) => {
                  const quiver = Number(event.target.value);
                  setTake({ ...take, quiver, can_save: false });
                  scheduleShape("quiver", { quiver });
                }}
                className="w-full"
              />
            </label>
            <label className="text-xs text-faint">
              Space / Special Effect
              <select
                value={take.space}
                aria-label="Space"
                onChange={(event) => {
                  const preset = event.target.value;
                  setTake({ ...take, space: preset, can_save: false });
                  scheduleShape("space", { preset });
                }}
                className="mt-1 block rounded-md border border-line bg-studio-900 px-2 py-1 text-sm text-ink capitalize"
              >
                {SPACES.map((preset) => (
                  <option key={preset} value={preset}>
                    {preset}
                  </option>
                ))}
              </select>
            </label>
          </div>
        ) : null}
        {!desk ? (
          <p className="text-sm text-muted">Trim and the sliders are a desk task. Record or drop a take that is already 5 to 15 seconds.</p>
        ) : null}
        {take ? (
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-faint">
              Clone with
              <select
                value={cloneEngine}
                onChange={(event) => setCloneEngine(event.target.value)}
                aria-label="Clone engine"
                className="ml-2 rounded-md border border-line bg-studio-900 px-1 py-1 text-sm text-ink"
              >
                {CLONE_ENGINES.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" onClick={runClone} className="rounded-md border border-line px-3 py-2 text-sm">
              {busy === "Clone test" && studio.switching ? `switching to ${studio.switching}` : "Clone test"}
            </button>
            {take.clone_url ? (
              <button
                type="button"
                onClick={() => togglePlay("clone", take.clone_url)}
                className="rounded-md border border-line px-3 py-2 text-sm text-ink"
              >
                {playingKind === "clone" ? "Pause Clone" : "Play Clone"}
              </button>
            ) : null}
            <button
              type="button"
              disabled={!take.can_save}
              onClick={save}
              className="rounded-md border border-accent px-3 py-2 text-sm disabled:opacity-40"
            >
              Save
            </button>
            <button type="button" onClick={discard} className="rounded-md border border-line px-3 py-2 text-sm text-muted">
              Discard
            </button>
          </div>
        ) : null}
        {busy ? <p className="text-sm text-muted">{busy}</p> : null}
        {error ? <p className="text-sm text-accent">{error}</p> : null}
      </div>
    </div>
  );
}
