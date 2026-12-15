// Roster for the open project. Each card picks an engine and a voice.
// New voice opens the cloning station. The lexicon is the respelling list.
import { useEffect, useState } from "react";
import { getJSON, send } from "./api.js";
import { useSession } from "./session.jsx";

const ENGINES = [
  { id: "kokoro", label: "Kokoro" },
  { id: "voxcpm2", label: "Vox" },
  { id: "chatterbox", label: "Chatterbox" },
];

export default function Cast({ projectId }) {
  const { openStation, rosterToken, setMode } = useSession();
  const [cards, setCards] = useState([]);
  const [catalog, setCatalog] = useState({});
  const [clones, setClones] = useState([]);
  const [name, setName] = useState("");
  const [lexiconOpen, setLexiconOpen] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!projectId) return undefined;
    let gone = false;
    Promise.all([
      getJSON(`/api/projects/${projectId}/roster`),
      getJSON("/api/speech/voices"),
      getJSON("/api/clones").catch(() => ({ clones: [] })),
    ])
      .then(([roster, voices, clonesData]) => {
        if (gone) return;
        setCards(roster.characters || []);
        setCatalog(voices.voices || {});
        setClones(clonesData.clones || []);
      })
      .catch((err) => {
        if (!gone) setError(err.message);
      });
    return () => {
      gone = true;
    };
  }, [projectId, rosterToken]);

  if (!projectId) {
    return <p className="px-4 py-3 text-sm text-muted">Open a project to see the cast.</p>;
  }

  async function addCharacter(event) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setError("");
    try {
      await send("POST", `/api/projects/${projectId}/characters`, { name: trimmed });
      setName("");
      const roster = await getJSON(`/api/projects/${projectId}/roster`);
      setCards(roster.characters || []);
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto">
      <form onSubmit={addCharacter} className="flex gap-2 px-4 py-3">
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="Character name"
          aria-label="Character name"
          className="min-w-0 flex-1 rounded-md border border-line bg-studio-950 px-2 py-1 text-sm"
        />
        <button type="submit" className="rounded-md border border-line px-2 py-1 text-xs text-muted">
          Add
        </button>
      </form>
      <div className="flex items-center justify-between px-4 pb-2">
        <button
          type="button"
          onClick={() => setMode("voices")}
          className="text-xs text-accent hover:underline font-medium"
        >
          Open Voice Studio & Cloning Station →
        </button>
      </div>
      {error ? <p className="px-4 text-sm text-accent">{error}</p> : null}
      <ul className="flex flex-col gap-2 px-4 pb-3">
        {cards.map((card) => (
          <Card
            key={card.id}
            card={card}
            projectId={projectId}
            catalog={catalog}
            clones={clones}
            onChange={setCards}
            onNewVoice={() => openStation(card.name)}
          />
        ))}
      </ul>
      {cards.length === 0 ? <p className="px-4 pb-3 text-sm text-muted">No characters yet.</p> : null}
      <button
        type="button"
        onClick={() => setLexiconOpen((open) => !open)}
        className="mx-4 mb-3 self-start text-xs text-muted underline"
      >
        {lexiconOpen ? "Hide pronunciation" : "Pronunciation"}
      </button>
      {lexiconOpen ? <Lexicon projectId={projectId} /> : null}
    </div>
  );
}

function Card({ card, projectId, catalog, clones = [], onChange, onNewVoice }) {
  const [engine, setEngine] = useState(card.engine || "kokoro");
  const [voiceId, setVoiceId] = useState(card.voice_id || "");
  const [selectedClone, setSelectedClone] = useState("");
  const voices = catalog[engine] || [];
  const saved = Boolean(card.reference_wav_path);
  const engineLabel = ENGINES.find((item) => item.id === card.engine)?.label || card.engine;
  const catalogName = (catalog[card.engine] || []).find((item) => item.id === card.voice_id)?.name;
  const voice = saved ? `Saved clone · ${engineLabel}` : catalogName || card.voice_id || "No voice yet";

  async function assignCatalog(event) {
    event.preventDefault();
    await send("POST", `/api/projects/${projectId}/characters/${encodeURIComponent(card.name)}/voice`, {
      engine,
      voice_id: voiceId,
      reference_wav_path: "",
    });
    const roster = await getJSON(`/api/projects/${projectId}/roster`);
    onChange(roster.characters || []);
  }

  async function assignLibraryClone(clonePath) {
    const targetClone = clones.find((c) => c.path === clonePath);
    if (!targetClone) return;
    await send("POST", `/api/projects/${projectId}/characters/${encodeURIComponent(card.name)}/voice`, {
      engine: "chatterbox",
      voice_id: "clone",
      reference_wav_path: targetClone.path,
    });
    const roster = await getJSON(`/api/projects/${projectId}/roster`);
    onChange(roster.characters || []);
    setSelectedClone("");
  }

  return (
    <li className="rounded-md border border-line bg-studio-950 p-3">
      <div className="flex items-center gap-2">
        <span className="h-3 w-3 shrink-0 rounded-full" style={{ background: card.color || "#c4b8a5" }} />
        <span className="truncate text-sm font-medium">{card.name}</span>
      </div>
      <p className="mt-1 text-xs text-muted">{voice}</p>
      {card.engine === "kokoro" && card.delivery_instructions ? (
        <p className="mt-1 text-xs text-faint">Kokoro ignores delivery notes.</p>
      ) : null}

      {/* Option 1: Pick from Voice Library if any saved clones exist */}
      {clones.length > 0 ? (
        <div className="mt-2 flex flex-col gap-1 border-t border-line/50 pt-2">
          <label className="text-xs text-faint">From Voice Library</label>
          <span className="flex gap-2">
            <select
              value={selectedClone}
              onChange={(e) => setSelectedClone(e.target.value)}
              className="min-w-0 flex-1 rounded-md border border-line bg-studio-900 px-1 py-1 text-xs"
            >
              <option value="">Select saved clone…</option>
              {clones.map((c) => (
                <option key={c.path} value={c.path}>
                  {c.name} ({Math.round(c.duration || 0)}s)
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={!selectedClone}
              onClick={() => assignLibraryClone(selectedClone)}
              className="rounded-md border border-accent/40 bg-accent/10 px-2.5 py-1 text-xs font-medium text-accent disabled:opacity-40"
            >
              Assign
            </button>
          </span>
        </div>
      ) : null}

      {/* Option 2: Catalog voice */}
      <form onSubmit={assignCatalog} className="mt-2 flex flex-col gap-2 border-t border-line/50 pt-2">
        <label className="text-xs text-faint">
          Catalog voice
          <span className="mt-1 flex gap-2">
            <select
              value={engine}
              onChange={(event) => {
                setEngine(event.target.value);
                setVoiceId("");
              }}
              aria-label={`${card.name} engine`}
              className="rounded-md border border-line bg-studio-900 px-1 py-1 text-xs"
            >
              {ENGINES.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
            <select
              value={voiceId}
              onChange={(event) => setVoiceId(event.target.value)}
              aria-label={`${card.name} voice`}
              className="min-w-0 flex-1 rounded-md border border-line bg-studio-900 px-1 py-1 text-xs"
            >
              <option value="">Choose</option>
              {voices.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
          </span>
        </label>
        <span className="flex gap-2">
          <button type="submit" disabled={!voiceId} className="rounded-md border border-line px-2 py-1 text-xs text-muted disabled:opacity-40">
            Assign
          </button>
          <button type="button" onClick={onNewVoice} className="rounded-md border border-accent/40 bg-accent/10 px-2 py-1 text-xs font-medium text-accent hover:bg-accent/20">
            Cloning station…
          </button>
        </span>
      </form>
    </li>
  );
}

function Lexicon({ projectId }) {
  const [rows, setRows] = useState([]);
  const [written, setWritten] = useState("");
  const [spoken, setSpoken] = useState("");

  async function load() {
    const data = await getJSON(`/api/projects/${projectId}/lexicon`);
    setRows(data.entries || []);
  }

  useEffect(() => {
    load().catch(() => {});
  }, [projectId]);

  async function add(event) {
    event.preventDefault();
    await send("POST", `/api/projects/${projectId}/lexicon`, { written, spoken });
    setWritten("");
    setSpoken("");
    await load();
  }

  async function remove(word) {
    await send("POST", `/api/projects/${projectId}/lexicon`, { written: word, spoken: "" });
    await load();
  }

  return (
    <div className="border-t border-line px-4 py-3">
      <h3 className="text-xs font-medium tracking-wide text-faint">Pronunciation</h3>
      <ul className="mt-2 flex flex-col gap-1">
        {rows.map((row) => (
          <li key={row.id || row.written} className="flex items-center justify-between gap-2 text-sm">
            <span>
              {row.written} <span className="text-faint">→</span> {row.spoken}
            </span>
            <button type="button" onClick={() => remove(row.written)} className="text-xs text-muted">
              Remove
            </button>
          </li>
        ))}
      </ul>
      <form onSubmit={add} className="mt-2 flex flex-col gap-2">
        <input
          value={written}
          onChange={(event) => setWritten(event.target.value)}
          placeholder="Written word"
          aria-label="Written word"
          className="rounded-md border border-line bg-studio-950 px-2 py-1 text-sm"
        />
        <input
          value={spoken}
          onChange={(event) => setSpoken(event.target.value)}
          placeholder="Spoken respelling"
          aria-label="Spoken respelling"
          className="rounded-md border border-line bg-studio-950 px-2 py-1 text-sm"
        />
        <button type="submit" className="self-start rounded-md border border-line px-2 py-1 text-xs text-muted">
          Add
        </button>
      </form>
    </div>
  );
}
