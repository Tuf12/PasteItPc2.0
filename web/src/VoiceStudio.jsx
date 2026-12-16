import { useEffect, useRef, useState } from "react";
import {
  Check,
  Mic,
  Music,
  Pause,
  Play,
  RotateCcw,
  Save,
  Scissors,
  Sliders,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Volume2,
} from "lucide-react";
import { getJSON, send, sendFile } from "./api.js";
import { useSession } from "./session.jsx";

const CLONE_ENGINES = [
  { id: "chatterbox", label: "Chatterbox Turbo" },
  { id: "voxcpm2", label: "VoxCPM2" },
];

const SPACES = ["dry", "hallway", "cave", "open air", "telephone", "radio", "inner thought"];

function recorderOptions() {
  if (typeof MediaRecorder === "undefined" || typeof MediaRecorder.isTypeSupported !== "function") {
    return {};
  }
  const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((type) =>
    MediaRecorder.isTypeSupported(type)
  );
  return mime ? { mimeType: mime } : {};
}

function microphoneError(err) {
  const name = err && err.name;
  if (name === "NotAllowedError" || name === "SecurityError") {
    return "The phone blocked the microphone. In Android, open Settings → Apps → Brave (or your browser) → Permissions → Microphone, and set Allow. Then tap Record Microphone again and tap Allow.";
  }
  if (name === "NotFoundError") {
    return "This phone did not report a microphone.";
  }
  if (name === "NotReadableError") {
    return "The microphone is busy in another app. Close that app, then tap Record Microphone again.";
  }
  return "Microphone access failed: " + ((err && err.message) || name || "unknown error");
}

const SAMPLE_TEXTS = [
  "The woods are lovely, dark and deep, but I have promises to keep.",
  "Hello! Welcome to PasteIt, your personal audiobook and voice studio.",
  "Wait... did you hear that strange sound coming from down the corridor?",
  "Commander, the auxiliary power is failing fast. What are our orders?",
];

// Two ordinary passages, about 32 words each. Read at a normal pace they
// land near 12 seconds: long enough for a clone, inside the 15 second cap.
// Tongue twisters and one-line hellos both make the clone mumble later.
const READING_PASSAGES = [
  {
    id: "room",
    label: "Quiet room",
    text: "The yellow lamp lit the quiet room. I set a fresh glass of water on the table, opened the window, and listened. The road ahead is bright, and the sky is clear.",
  },
  {
    id: "river",
    label: "River path",
    text: "A bird called from the far bank as the river ran past yellow flowers. I walked the path with a fresh apple in my hand, and the morning air was cool and clear.",
  },
];

const RECORD_LIMIT_SECONDS = 16;

function recordCue(seconds) {
  if (seconds < 8) return "Keep reading. A useful take finishes near 12 seconds.";
  if (seconds <= 14) return "Good length. Finish the last sentence, then stop.";
  return "Stop. Past 15 seconds the clone starts to mumble.";
}

export default function VoiceStudio({ initialCharacter = "", initialTab = "playground" }) {
  const { studio, playClip, releaseClip, takeNote, bumpRoster } = useSession();
  const [activeTab, setActiveTab] = useState(initialTab); // "playground" | "station" | "library"

  // Catalog and voices
  const [catalog, setCatalog] = useState({ kokoro: [], voxcpm2: [], chatterbox: [] });
  const [clones, setClones] = useState([]);
  const [roster, setRoster] = useState([]);

  // Playground state
  const [playEngine, setPlayEngine] = useState("kokoro");
  const [playVoice, setPlayVoice] = useState("af_bella");
  const [playInstructions, setPlayInstructions] = useState("");
  const [playText, setPlayText] = useState(SAMPLE_TEXTS[1]);
  const [playSpeed, setPlaySpeed] = useState(1.0);
  const [playAuditioning, setPlayAuditioning] = useState(false);
  const [playAudioUrl, setPlayAudioUrl] = useState(null);
  const [playAudioDuration, setPlayAudioDuration] = useState(0);
  const [playAudioPlaying, setPlayAudioPlaying] = useState(false);
  const playAudioRef = useRef(null);

  // Cloning Station state
  const [take, setTake] = useState(null);
  const [characterName, setCharacterName] = useState(initialCharacter || "New Voice");
  const [selectedTargetChar, setSelectedTargetChar] = useState(initialCharacter || "");
  const [sourceEngine, setSourceEngine] = useState("kokoro");
  const [sourceVoice, setSourceVoice] = useState("af_bella");
  const [readingId, setReadingId] = useState(READING_PASSAGES[0].id);
  const [cloneEngine, setCloneEngine] = useState("chatterbox");
  const [cloneSentence, setCloneSentence] = useState("Hello, I am your new character voice.");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [recordNote, setRecordNote] = useState("");

  // Dedicated audio player for takes
  const [playingKind, setPlayingKind] = useState(null); // "source" | "preview" | "clone" | null
  const takeAudioRef = useRef(null);

  // Waveform
  const waveHost = useRef(null);
  const surferRef = useRef(null);
  const trimTimer = useRef(0);
  const shapeTimer = useRef(0);
  const recorderRef = useRef(null);
  const recordTimerRef = useRef(0);
  const recordSecondsRef = useRef(0);

  // Library playing state
  const [playingCloneUrl, setPlayingCloneUrl] = useState(null);
  const libraryAudioRef = useRef(null);

  // Load voices, clones, and project characters
  const loadData = () => {
    getJSON("/api/speech/voices")
      .then((data) => setCatalog(data.voices || {}))
      .catch(() => {});

    getJSON("/api/clones")
      .then((data) => setClones(data.clones || []))
      .catch(() => {});

    if (studio.project_id) {
      getJSON(`/api/projects/${studio.project_id}/roster`)
        .then((data) => setRoster(data.characters || []))
        .catch(() => {});
    }
  };

  useEffect(() => {
    loadData();
  }, [studio.project_id]);

  useEffect(() => {
    if (initialCharacter) {
      setCharacterName(initialCharacter);
      setSelectedTargetChar(initialCharacter);
      setActiveTab("station");
    }
  }, [initialCharacter]);

  // Handle incoming take notifications over SSE
  useEffect(() => {
    if (!takeNote) return;
    if (takeNote.status === "error") {
      setError(takeNote.detail || "The take operation failed");
      setBusy("");
      return;
    }
    if (takeNote.take) {
      setTake(takeNote.take);
      setError("");
      setBusy("");
      if (takeNote.status === "tested") {
        playTakeClip("clone", takeNote.take.clone_url);
      }
    }
  }, [takeNote]);

  // Initialize wavesurfer when take.source_url is ready
  useEffect(() => {
    if (!take?.source_url || !waveHost.current || activeTab !== "station") return undefined;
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
        height: 80,
        interact: true,
        cursorWidth: 2,
        cursorColor: "#d4b483",
        waveColor: "#4a4843",
        progressColor: "#d4b483",
      });
      const regions = surfer.registerPlugin(Regions.create());
      surfer.setVolume(0);
      surferRef.current = surfer;

      surfer.on("ready", () => {
        regions.addRegion({
          start: take.start || 0,
          end: take.end || surfer.getDuration(),
          color: "rgba(212, 180, 131, 0.25)",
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
      surferRef.current = null;
    };
  }, [take?.id, take?.source_url, activeTab]);

  // Clean up audio on unmount
  useEffect(() => {
    return () => {
      releaseClip();
      window.clearInterval(recordTimerRef.current);
    };
  }, [releaseClip]);

  // --- Audition / Playground Handlers ---
  async function runAudition() {
    setError("");
    setPlayAuditioning(true);
    setPlayAudioPlaying(false);
    try {
      const res = await send("POST", "/api/speech/audition", {
        engine: playEngine,
        voice_id: playVoice,
        text: playText,
        speed: playSpeed,
        play: false, // We use local audio player in the tab
      });
      setPlayAudioUrl(res.url);
      setPlayAudioDuration(res.duration || 0);
      if (playAudioRef.current) {
        playAudioRef.current.src = res.url;
        playAudioRef.current.playbackRate = playSpeed;
        playAudioRef.current.play().catch(() => {});
        setPlayAudioPlaying(true);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setPlayAuditioning(false);
    }
  }

  function togglePlayAudio() {
    if (!playAudioRef.current) return;
    if (playAudioPlaying) {
      playAudioRef.current.pause();
      setPlayAudioPlaying(false);
    } else {
      playAudioRef.current.play().catch(() => {});
      setPlayAudioPlaying(true);
    }
  }

  function sendPlaygroundToStation() {
    setSourceEngine(playEngine);
    setSourceVoice(playVoice);
    setActiveTab("station");
  }

  // --- Cloning Station Handlers ---
  async function uploadFile(file) {
    setError("");
    setBusy("Reading take file...");
    try {
      const res = await sendFile("/api/takes/file", file);
      setTake(res);
      setPlayingKind(null);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  }

  function stopRecorder(note) {
    const media = recorderRef.current;
    recorderRef.current = null;
    setRecording(false);
    window.clearInterval(recordTimerRef.current);
    if (note) setRecordNote(note);
    if (media && media.state !== "inactive") media.stop();
  }

  async function toggleRecord() {
    if (recording) {
      stopRecorder("");
      return;
    }
    setError("");
    if (!window.isSecureContext || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      setError(
        "This phone will not open the microphone on an http address. Open the https page instead, then allow the microphone."
      );
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const options = recorderOptions();
      const media = new MediaRecorder(stream, options);
      const chunks = [];
      media.ondataavailable = (e) => {
        if (e.data.size) chunks.push(e.data);
      };
      media.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        const mime = media.mimeType || options.mimeType || "audio/webm";
        const blob = new Blob(chunks, { type: mime });
        const ext = mime.includes("mp4") ? "m4a" : "webm";
        uploadFile(new File([blob], `microphone.${ext}`, { type: blob.type }));
      };
      recorderRef.current = media;
      media.start();
      recordSecondsRef.current = 0;
      setRecordSeconds(0);
      setRecordNote("");
      setRecording(true);
      recordTimerRef.current = window.setInterval(() => {
        recordSecondsRef.current += 1;
        const seconds = recordSecondsRef.current;
        setRecordSeconds(seconds);
        if (seconds >= RECORD_LIMIT_SECONDS) {
          stopRecorder(
            "Stopped at 16 seconds so the clip stays short enough to clone. Trim any silence at the ends."
          );
        }
      }, 1000);
    } catch (err) {
      setError(microphoneError(err));
    }
  }

  function generateCatalogTake() {
    setError("");
    setBusy("Generating source take from catalog voice...");
    const passage = READING_PASSAGES.find((item) => item.id === readingId) || READING_PASSAGES[0];
    send("POST", "/api/takes/catalog", {
      engine: sourceEngine,
      voice_id: sourceVoice,
      text: passage.text,
    }).catch((err) => {
      setBusy("");
      setError(err.message);
    });
  }

  function scheduleShape(field, body) {
    window.clearTimeout(shapeTimer.current);
    shapeTimer.current = window.setTimeout(async () => {
      try {
        await send("POST", `/api/takes/${take.id}/${field}`, body);
        const preview = await send("POST", `/api/takes/${take.id}/preview`);
        setTake(preview);
        setError("");
        playTakeClip("preview", preview.preview_url);
      } catch (err) {
        setError(err.message);
      }
    }, 200);
  }

  async function cutSilence() {
    if (!take) return;
    try {
      const next = await send("POST", `/api/takes/${take.id}/trim`, { silence: true });
      setTake(next);
      setError("");
    } catch (err) {
      setError(err.message);
    }
  }

  function runCloneTest() {
    if (!take) return;
    setError("");
    setBusy(`Running clone test on ${cloneEngine}...`);
    send("POST", `/api/takes/${take.id}/clone`, {
      engine: cloneEngine,
      text: cloneSentence,
    }).catch((err) => {
      setBusy("");
      setError(err.message);
    });
  }

  function playTakeClip(kind, url) {
    if (!url) return;
    if (takeAudioRef.current) {
      if (playingKind === kind) {
        takeAudioRef.current.pause();
        setPlayingKind(null);
        return;
      }
      takeAudioRef.current.src = url;
      takeAudioRef.current.play().catch(() => {});
      setPlayingKind(kind);
    }
  }

  async function saveVoice() {
    if (!take) return;
    try {
      const nameToSave = characterName.trim() || selectedTargetChar || "New Cloned Voice";
      await send("POST", `/api/takes/${take.id}/save`, { name: nameToSave });
      bumpRoster();
      loadData();
      setTake(null);
      setPlayingKind(null);
      setActiveTab("library");
    } catch (err) {
      setError(err.message);
    }
  }

  async function discardTake() {
    if (take) {
      await send("DELETE", `/api/takes/${take.id}`).catch(() => {});
      setTake(null);
      setPlayingKind(null);
    }
  }

  // --- Voice Library Handlers ---
  function playClone(url) {
    if (!libraryAudioRef.current) return;
    if (playingCloneUrl === url) {
      libraryAudioRef.current.pause();
      setPlayingCloneUrl(null);
    } else {
      libraryAudioRef.current.src = url;
      libraryAudioRef.current.play().catch(() => {});
      setPlayingCloneUrl(url);
    }
  }

  async function deleteClone(clone) {
    if (!confirm(`Delete cloned voice "${clone.name}"?`)) return;
    try {
      await send("DELETE", `/api/clones/${clone.project_id}/${encodeURIComponent(clone.name)}.wav`);
      loadData();
    } catch (err) {
      setError(err.message);
    }
  }

  async function assignCloneToCharacter(clone, targetChar) {
    if (!studio.project_id || !targetChar) return;
    try {
      await send("POST", `/api/projects/${studio.project_id}/characters/${encodeURIComponent(targetChar)}/voice`, {
        engine: "chatterbox",
        voice_id: "clone",
        reference_wav_path: clone.path,
      });
      bumpRoster();
      alert(`Voice "${clone.name}" assigned to ${targetChar}!`);
    } catch (err) {
      setError(err.message);
    }
  }

  const duration = take ? take.end - take.start : 0;
  const isDurationValid = duration >= 5.0 && duration <= 15.0;

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-auto bg-studio-950 p-4 md:p-6 text-ink">
      {/* Hidden dedicated audio elements */}
      <audio
        ref={playAudioRef}
        onEnded={() => setPlayAudioPlaying(false)}
        className="hidden"
      />
      <audio
        ref={takeAudioRef}
        onEnded={() => setPlayingKind(null)}
        className="hidden"
      />
      <audio
        ref={libraryAudioRef}
        onEnded={() => setPlayingCloneUrl(null)}
        className="hidden"
      />

      {/* Header & Tabs */}
      <div className="flex flex-col gap-3 border-b border-line pb-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-lg font-semibold tracking-tight">Voice Studio & Cloning Station</h2>
          <p className="text-xs text-muted">Audition speech models, craft reference takes with pitch & space, and build saved clones.</p>
        </div>
        <div className="flex rounded-lg border border-line bg-studio-900 p-1 text-xs">
          <button
            type="button"
            onClick={() => setActiveTab("playground")}
            className={`rounded-md px-3 py-1.5 font-medium transition-colors ${
              activeTab === "playground" ? "bg-studio-800 text-ink shadow-sm" : "text-muted hover:text-ink"
            }`}
          >
            Playground
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("station")}
            className={`rounded-md px-3 py-1.5 font-medium transition-colors ${
              activeTab === "station" ? "bg-studio-800 text-ink shadow-sm" : "text-muted hover:text-ink"
            }`}
          >
            Cloning Station {take ? "· Active" : ""}
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("library")}
            className={`rounded-md px-3 py-1.5 font-medium transition-colors ${
              activeTab === "library" ? "bg-studio-800 text-ink shadow-sm" : "text-muted hover:text-ink"
            }`}
          >
            Voice Library ({clones.length})
          </button>
        </div>
      </div>

      {error ? (
        <div className="mt-3 rounded-md border border-accent/40 bg-accent/10 px-4 py-2 text-xs text-accent">
          <p>{error}</p>
          {!window.isSecureContext && studio.phone_https ? (
            <a className="mt-1 inline-block underline" href={studio.phone_https}>
              Open {studio.phone_https}
            </a>
          ) : null}
        </div>
      ) : null}

      {busy ? (
        <div className="mt-3 flex items-center gap-2 rounded-md border border-line bg-studio-900 px-4 py-2 text-xs text-muted">
          <span className="h-2 w-2 animate-ping rounded-full bg-accent" />
          <span>{busy}</span>
        </div>
      ) : null}

      {/* TAB 1: PLAYGROUND */}
      {activeTab === "playground" && (
        <div className="mt-4 flex flex-col gap-6 max-w-4xl">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {/* Engine Selection */}
            <div className="rounded-lg border border-line bg-studio-900 p-4">
              <label className="text-xs font-semibold uppercase tracking-wider text-faint">1. Speech Engine</label>
              <div className="mt-2 flex flex-col gap-2">
                {[
                  { id: "kokoro", label: "Kokoro 82M", desc: "Fast, natural American & British accents" },
                  { id: "voxcpm2", label: "VoxCPM2", desc: "Stylized characters, emotions & delivery instructions" },
                  { id: "chatterbox", label: "Chatterbox Turbo", desc: "Cloned speech with tags ([laugh], [sigh])" },
                ].map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      setPlayEngine(item.id);
                      if (item.id === "kokoro") setPlayVoice("af_bella");
                      else if (item.id === "voxcpm2") setPlayVoice("clear_narrator");
                      else setPlayVoice("builtin");
                    }}
                    className={`flex flex-col rounded-md border p-2.5 text-left transition-all ${
                      playEngine === item.id ? "border-accent bg-studio-950 text-ink" : "border-line bg-studio-900 text-muted"
                    }`}
                  >
                    <span className="text-xs font-medium">{item.label}</span>
                    <span className="text-[11px] text-faint mt-0.5">{item.desc}</span>
                  </button>
                ))}
              </div>
            </div>

            {/* Voice Selection */}
            <div className="rounded-lg border border-line bg-studio-900 p-4 md:col-span-2">
              <label className="text-xs font-semibold uppercase tracking-wider text-faint">2. Select Voice</label>
              <div className="mt-2 flex flex-col gap-3">
                {playEngine === "kokoro" ? (
                  <div>
                    <select
                      value={playVoice}
                      onChange={(e) => setPlayVoice(e.target.value)}
                      className="w-full rounded-md border border-line bg-studio-950 px-3 py-2 text-sm text-ink"
                    >
                      {(catalog.kokoro || []).map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1 text-[11px] text-faint">Kokoro provides 28 varied American & British male/female voices.</p>
                  </div>
                ) : playEngine === "voxcpm2" ? (
                  <div className="flex flex-col gap-2">
                    <select
                      value={playVoice}
                      onChange={(e) => {
                        const next = e.target.value;
                        setPlayVoice(next);
                        const match = (catalog.voxcpm2 || []).find((v) => v.id === next);
                        if (match?.instructions) setPlayInstructions(match.instructions);
                      }}
                      className="w-full rounded-md border border-line bg-studio-950 px-3 py-2 text-sm text-ink"
                    >
                      {(catalog.voxcpm2 || []).map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name}
                        </option>
                      ))}
                    </select>
                    <label className="text-[11px] text-faint">
                      Delivery instructions (optional style prompt)
                      <textarea
                        value={playInstructions}
                        onChange={(e) => setPlayInstructions(e.target.value)}
                        placeholder="e.g. calm narrator, warm adult woman, speaking excitedly"
                        rows={2}
                        className="mt-1 w-full rounded-md border border-line bg-studio-950 p-2 text-xs text-ink"
                      />
                    </label>
                  </div>
                ) : (
                  <div>
                    <select
                      value={playVoice}
                      onChange={(e) => setPlayVoice(e.target.value)}
                      className="w-full rounded-md border border-line bg-studio-950 px-3 py-2 text-sm text-ink"
                    >
                      {(catalog.chatterbox || []).map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.name}
                        </option>
                      ))}
                    </select>
                    <p className="mt-1 text-[11px] text-faint">Turbo clones stock reference audio or uses the built-in speaker.</p>
                  </div>
                )}

                {/* Speed Controls */}
                <div className="flex items-center gap-3 pt-2 border-t border-line">
                  <span className="text-xs text-faint">Speed:</span>
                  {[0.8, 1.0, 1.25, 1.5].map((rate) => (
                    <button
                      key={rate}
                      type="button"
                      onClick={() => setPlaySpeed(rate)}
                      className={`rounded px-2 py-1 text-xs ${
                        playSpeed === rate ? "bg-studio-800 text-ink font-semibold" : "text-muted hover:text-ink"
                      }`}
                    >
                      {rate}×
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>

          {/* Test Sentence Input */}
          <div className="rounded-lg border border-line bg-studio-900 p-4">
            <div className="flex items-center justify-between mb-2">
              <label className="text-xs font-semibold uppercase tracking-wider text-faint">3. Test Text</label>
              <div className="flex gap-1">
                {SAMPLE_TEXTS.map((sample, i) => (
                  <button
                    key={i}
                    type="button"
                    onClick={() => setPlayText(sample)}
                    className="rounded border border-line px-2 py-0.5 text-[11px] text-muted hover:text-ink"
                  >
                    Sample {i + 1}
                  </button>
                ))}
              </div>
            </div>
            <textarea
              value={playText}
              onChange={(e) => setPlayText(e.target.value)}
              rows={3}
              className="w-full rounded-md border border-line bg-studio-950 p-3 text-sm text-ink font-sans focus:outline-none focus:border-accent"
              placeholder="Type what you want this voice to say..."
            />

            <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-3">
                <button
                  type="button"
                  disabled={playAuditioning || !playText.trim()}
                  onClick={runAudition}
                  className="flex items-center gap-2 rounded-md bg-accent px-4 py-2 text-sm font-medium text-studio-950 disabled:opacity-50 hover:opacity-90"
                >
                  <Sparkles size={16} />
                  {playAuditioning ? "Auditioning..." : "Audition Voice"}
                </button>

                {playAudioUrl ? (
                  <button
                    type="button"
                    onClick={togglePlayAudio}
                    className="flex items-center gap-2 rounded-md border border-line bg-studio-950 px-3 py-2 text-sm text-ink"
                  >
                    {playAudioPlaying ? <Pause size={15} /> : <Play size={15} />}
                    {playAudioPlaying ? "Pause" : "Play Audio"}
                    {playAudioDuration ? <span className="text-faint text-xs">({playAudioDuration.toFixed(1)}s)</span> : null}
                  </button>
                ) : null}
              </div>

              <button
                type="button"
                onClick={sendPlaygroundToStation}
                className="flex items-center gap-1.5 text-xs text-muted hover:text-ink underline"
              >
                Use this voice as take in Cloning Station →
              </button>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: CLONING STATION */}
      {activeTab === "station" && (
        <div className="mt-4 flex flex-col gap-6 max-w-4xl">
          {/* Top Take Source Bar */}
          <div className="rounded-lg border border-line bg-studio-900 p-4">
            <div className="flex items-center justify-between mb-3 gap-3">
              <span className="text-xs font-semibold uppercase tracking-wider text-faint">Step 1 · Read this, then record</span>
              {take ? (
                <span className="text-xs text-accent font-medium">Active Take ID: {take.id.slice(0, 8)}...</span>
              ) : null}
            </div>

            <p className="text-xs text-muted leading-relaxed">
              Read every word, in the voice this character should have. The clone copies this pace, this tone, and these sounds. One person, a quiet room, no music. A short hello or a noisy clip is why a saved voice mumbles instead of reading the script.
            </p>

            <div className="mt-3 flex flex-wrap gap-1">
              {READING_PASSAGES.map((passage) => (
                <button
                  key={passage.id}
                  type="button"
                  disabled={recording}
                  onClick={() => setReadingId(passage.id)}
                  className={`rounded border px-2 py-0.5 text-[11px] ${
                    readingId === passage.id
                      ? "border-accent bg-studio-800 text-ink"
                      : "border-line text-muted hover:text-ink"
                  } disabled:opacity-50`}
                >
                  {passage.label}
                </button>
              ))}
            </div>

            <p
              className={`mt-3 rounded-md border border-line bg-studio-950 px-4 py-4 text-ink leading-relaxed ${
                recording || !take ? "text-lg md:text-xl" : "text-base"
              }`}
            >
              {(READING_PASSAGES.find((item) => item.id === readingId) || READING_PASSAGES[0]).text}
            </p>
            <p className="mt-2 text-[11px] text-faint">
              About 12 seconds at a normal pace. Under 5 seconds is refused. Over 15 seconds makes a worse clone.
            </p>

            {recording ? (
              <p
                className={`mt-2 text-xs font-medium ${
                  recordSeconds >= 8 && recordSeconds <= 14 ? "text-emerald-400" : "text-amber-400"
                }`}
              >
                {recordCue(recordSeconds)}
              </p>
            ) : null}
            {recordNote ? <p className="mt-2 text-xs text-amber-400">{recordNote}</p> : null}

            <div className="mt-4 flex flex-wrap items-center gap-3">
              {/* Record Mic */}
              <button
                type="button"
                onClick={toggleRecord}
                className={`flex items-center gap-2 rounded-md border px-3 py-2 text-sm font-medium transition-colors ${
                  recording
                    ? "border-red-500 bg-red-950/40 text-red-200 animate-pulse"
                    : "border-line bg-studio-950 text-ink hover:border-muted"
                }`}
              >
                {recording ? <Square size={16} /> : <Mic size={16} />}
                {recording ? `Recording... (${recordSeconds}s)` : "Record Microphone"}
              </button>

              {/* Upload Drop */}
              <label className="flex items-center gap-2 rounded-md border border-line bg-studio-950 px-3 py-2 text-sm text-ink cursor-pointer hover:border-muted">
                <Upload size={16} />
                <span>Upload WAV / MP3</span>
                <input
                  type="file"
                  accept=".wav,.mp3,audio/wav,audio/mpeg"
                  className="sr-only"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) uploadFile(f);
                  }}
                />
              </label>

              {/* Catalog Generate */}
              <div className="flex items-center gap-2 rounded-md border border-line bg-studio-950 px-2 py-1">
                <span className="text-xs text-faint">From Catalog:</span>
                <select
                  value={sourceEngine}
                  onChange={(e) => {
                    setSourceEngine(e.target.value);
                    if (e.target.value === "kokoro") setSourceVoice("af_bella");
                    else if (e.target.value === "voxcpm2") setSourceVoice("clear_narrator");
                    else setSourceVoice("builtin");
                  }}
                  className="rounded bg-studio-900 border border-line px-1.5 py-1 text-xs text-ink"
                >
                  <option value="kokoro">Kokoro</option>
                  <option value="voxcpm2">Vox</option>
                  <option value="chatterbox">Chatterbox</option>
                </select>

                <select
                  value={sourceVoice}
                  onChange={(e) => setSourceVoice(e.target.value)}
                  className="rounded bg-studio-900 border border-line px-1.5 py-1 text-xs text-ink max-w-[140px] truncate"
                >
                  {(catalog[sourceEngine] || []).map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.name}
                    </option>
                  ))}
                </select>

                <button
                  type="button"
                  onClick={generateCatalogTake}
                  className="rounded bg-studio-800 border border-line px-2.5 py-1 text-xs font-medium text-ink hover:bg-studio-700"
                >
                  Speak passage
                </button>
              </div>
            </div>
            <p className="mt-3 text-[11px] text-faint">
              Speak passage uses a catalog voice on this same text, when you are not recording yourself. If the clone test below mumbles, discard it and record the passage again. Pitch and space will not repair a muddy take.
            </p>
          </div>

          {/* If a take exists: Trimmer, Manipulator, and Clone Test */}
          {take ? (
            <div className="flex flex-col gap-6">
              {/* Step 2: Waveform & Trimmer */}
              <div className="rounded-lg border border-line bg-studio-900 p-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-faint">Step 2 · Trim Take</span>
                  <div className="flex items-center gap-2">
                    <span
                      className={`text-xs px-2 py-0.5 rounded font-mono ${
                        isDurationValid ? "bg-emerald-950/60 text-emerald-400 border border-emerald-800" : "bg-amber-950/60 text-amber-400 border border-amber-800"
                      }`}
                    >
                      Duration: {duration.toFixed(1)}s (5–15s enforced)
                    </span>
                  </div>
                </div>

                <div ref={waveHost} className="rounded-md border border-line bg-studio-950 p-2" />

                <div className="mt-3 flex flex-wrap items-center justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => playTakeClip("source", take.source_url)}
                      className="flex items-center gap-1.5 rounded-md border border-line bg-studio-950 px-3 py-1.5 text-xs text-ink"
                    >
                      {playingKind === "source" ? <Pause size={14} /> : <Play size={14} />}
                      {playingKind === "source" ? "Pause Source Take" : "Play Source Take"}
                    </button>
                    <button
                      type="button"
                      onClick={cutSilence}
                      className="flex items-center gap-1.5 rounded-md border border-line bg-studio-950 px-3 py-1.5 text-xs text-muted hover:text-ink"
                    >
                      <Scissors size={14} />
                      Cut Head & Tail Silence
                    </button>
                  </div>
                  <span className="text-[11px] text-faint">Drag region handles to isolate clean speech without noise.</span>
                </div>
              </div>

              {/* Step 3: Voice Manipulator */}
              <div className="rounded-lg border border-line bg-studio-900 p-4">
                <div className="flex items-center justify-between mb-3">
                  <span className="text-xs font-semibold uppercase tracking-wider text-faint">
                    Step 3 · Voice Manipulator (Pitch, Pace & Space)
                  </span>
                  <button
                    type="button"
                    onClick={() => playTakeClip("preview", take.preview_url)}
                    className="flex items-center gap-1.5 rounded-md border border-accent bg-studio-950 px-3 py-1.5 text-xs text-ink font-medium"
                  >
                    {playingKind === "preview" ? <Pause size={14} /> : <Play size={14} />}
                    {playingKind === "preview" ? "Pause Shaped Preview" : "Play Shaped Preview"}
                  </button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  {/* Pitch Slider */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Pitch Shift</span>
                      <span className="font-mono text-ink">
                        {take.pitch > 0 ? `+${take.pitch}` : take.pitch} semitones
                      </span>
                    </div>
                    <input
                      type="range"
                      min="-6"
                      max="6"
                      step="1"
                      value={take.pitch}
                      aria-label="Pitch Shift"
                      onChange={(e) => {
                        const semitones = Number(e.target.value);
                        setTake({ ...take, pitch: semitones, can_save: false });
                        scheduleShape("pitch", { semitones });
                      }}
                      className="w-full accent-accent"
                    />
                    <span className="text-[11px] text-faint">Formants preserved (prevents chipmunk effect).</span>
                  </div>

                  {/* Pace Slider */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Pace (Speed)</span>
                      <span className="font-mono text-ink">{take.pace.toFixed(2)}×</span>
                    </div>
                    <input
                      type="range"
                      min="0.8"
                      max="1.3"
                      step="0.05"
                      value={take.pace}
                      aria-label="Pace"
                      onChange={(e) => {
                        const pace = Number(e.target.value);
                        setTake({ ...take, pace, can_save: false });
                        scheduleShape("pace", { pace });
                      }}
                      className="w-full accent-accent"
                    />
                    <span className="text-[11px] text-faint">atempo filter, preserves exact pitch.</span>
                  </div>

                  {/* Space Preset */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Acoustic Space</span>
                      <span className="capitalize font-mono text-ink">{take.space}</span>
                    </div>
                    <select
                      value={take.space}
                      aria-label="Acoustic Space"
                      onChange={(e) => {
                        const preset = e.target.value;
                        setTake({ ...take, space: preset, can_save: false });
                        scheduleShape("space", { preset });
                      }}
                      className="w-full rounded-md border border-line bg-studio-950 px-3 py-1.5 text-xs text-ink capitalize"
                    >
                      {SPACES.map((space) => (
                        <option key={space} value={space}>
                          {space}
                        </option>
                      ))}
                    </select>
                    <span className="text-[11px] text-faint">Ffmpeg spatial acoustic modeling.</span>
                  </div>

                  {/* Bass Slider */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Bass (Weight)</span>
                      <span className="font-mono text-ink">
                        {(take.bass ?? 0) > 0 ? `+${take.bass}` : take.bass ?? 0} dB
                      </span>
                    </div>
                    <input
                      type="range"
                      min="-10"
                      max="10"
                      step="0.5"
                      value={take.bass ?? 0}
                      aria-label="Bass"
                      onChange={(e) => {
                        const bass = Number(e.target.value);
                        setTake({ ...take, bass, can_save: false });
                        scheduleShape("bass", { bass });
                      }}
                      className="w-full accent-accent"
                    />
                    <span className="text-[11px] text-faint">Chest / boom. Pure EQ, can't ping.</span>
                  </div>

                  {/* Treble Slider */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Treble (Crisp)</span>
                      <span className="font-mono text-ink">
                        {(take.treble ?? 0) > 0 ? `+${take.treble}` : take.treble ?? 0} dB
                      </span>
                    </div>
                    <input
                      type="range"
                      min="-10"
                      max="10"
                      step="0.5"
                      value={take.treble ?? 0}
                      aria-label="Treble"
                      onChange={(e) => {
                        const treble = Number(e.target.value);
                        setTake({ ...take, treble, can_save: false });
                        scheduleShape("treble", { treble });
                      }}
                      className="w-full accent-accent"
                    />
                    <span className="text-[11px] text-faint">Brightness / hiss. Pure EQ, can't ping.</span>
                  </div>

                  {/* Quiver Slider */}
                  <div className="flex flex-col gap-1.5">
                    <div className="flex justify-between text-xs">
                      <span className="text-faint">Quiver (Wobble)</span>
                      <span className="font-mono text-ink">{(take.quiver ?? 0).toFixed(2)}</span>
                    </div>
                    <input
                      type="range"
                      min="0"
                      max="1"
                      step="0.05"
                      value={take.quiver ?? 0}
                      aria-label="Quiver"
                      onChange={(e) => {
                        const quiver = Number(e.target.value);
                        setTake({ ...take, quiver, can_save: false });
                        scheduleShape("quiver", { quiver });
                      }}
                      className="w-full accent-accent"
                    />
                    <span className="text-[11px] text-faint">0 steady, 1.0 shaky wizard vibrato.</span>
                  </div>
                </div>
              </div>

              {/* Step 4 & 5: Clone Test & Save */}
              <div className="rounded-lg border border-line bg-studio-900 p-4">
                <span className="text-xs font-semibold uppercase tracking-wider text-faint">Step 4 & 5 · Clone Test & Save</span>
                
                <div className="mt-3 flex flex-col gap-4">
                  <div className="flex flex-wrap items-center gap-3">
                    <label className="text-xs text-faint">
                      Clone Engine:
                      <select
                        value={cloneEngine}
                        onChange={(e) => setCloneEngine(e.target.value)}
                        className="ml-2 rounded-md border border-line bg-studio-950 px-2 py-1 text-xs text-ink"
                      >
                        {CLONE_ENGINES.map((item) => (
                          <option key={item.id} value={item.id}>
                            {item.label}
                          </option>
                        ))}
                      </select>
                    </label>

                    <input
                      type="text"
                      value={cloneSentence}
                      onChange={(e) => setCloneSentence(e.target.value)}
                      placeholder="Test sentence for clone..."
                      className="flex-1 min-w-[240px] rounded-md border border-line bg-studio-950 px-3 py-1.5 text-xs text-ink"
                    />

                    <button
                      type="button"
                      disabled={!isDurationValid}
                      onClick={runCloneTest}
                      className="rounded-md border border-accent bg-studio-950 px-4 py-1.5 text-xs font-medium text-ink disabled:opacity-40 hover:bg-studio-800"
                    >
                      Run Clone Test
                    </button>

                    {take.clone_url ? (
                      <button
                        type="button"
                        onClick={() => playTakeClip("clone", take.clone_url)}
                        className="flex items-center gap-1.5 rounded-md border border-line bg-studio-950 px-3 py-1.5 text-xs text-ink"
                      >
                        {playingKind === "clone" ? <Pause size={14} /> : <Play size={14} />}
                        {playingKind === "clone" ? "Pause Clone" : "Play Clone"}
                      </button>
                    ) : null}
                  </div>

                  {/* Save Section */}
                  <div className="flex flex-wrap items-center justify-between gap-4 pt-3 border-t border-line">
                    <div className="flex flex-wrap items-center gap-3">
                      <label className="text-xs text-faint">
                        Voice Name:
                        <input
                          type="text"
                          value={characterName}
                          onChange={(e) => setCharacterName(e.target.value)}
                          className="ml-2 rounded-md border border-line bg-studio-950 px-2 py-1 text-xs text-ink"
                        />
                      </label>

                      {roster.length > 0 ? (
                        <label className="text-xs text-faint">
                          Assign to Cast:
                          <select
                            value={selectedTargetChar}
                            onChange={(e) => {
                              setSelectedTargetChar(e.target.value);
                              if (e.target.value) setCharacterName(e.target.value);
                            }}
                            className="ml-2 rounded-md border border-line bg-studio-950 px-2 py-1 text-xs text-ink"
                          >
                            <option value="">Save to library only</option>
                            {roster.map((c) => (
                              <option key={c.name} value={c.name}>
                                {c.name}
                              </option>
                            ))}
                          </select>
                        </label>
                      ) : null}
                    </div>

                    <div className="flex items-center gap-2">
                      <button
                        type="button"
                        disabled={!take.can_save}
                        onClick={saveVoice}
                        className="flex items-center gap-1.5 rounded-md bg-accent px-4 py-2 text-xs font-semibold text-studio-950 disabled:opacity-40 hover:opacity-90"
                      >
                        <Save size={15} />
                        Save Voice
                      </button>
                      <button
                        type="button"
                        onClick={discardTake}
                        className="rounded-md border border-line bg-studio-950 px-3 py-2 text-xs text-muted hover:text-ink"
                      >
                        Discard
                      </button>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="rounded-lg border border-line bg-studio-900/50 p-8 text-center text-muted">
              <Sliders size={32} className="mx-auto text-faint mb-2" />
              <p className="text-sm">No take loaded yet.</p>
              <p className="text-xs text-faint mt-1">Read the passage above into the microphone, upload a WAV/MP3 of that same kind of read, or speak it with a catalog voice.</p>
            </div>
          )}
        </div>
      )}

      {/* TAB 3: VOICE LIBRARY */}
      {activeTab === "library" && (
        <div className="mt-4 flex flex-col gap-4 max-w-4xl">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-faint">Saved Cloned Voices</span>
            <button
              type="button"
              onClick={() => setActiveTab("station")}
              className="text-xs text-accent hover:underline"
            >
              + Create New Cloned Voice
            </button>
          </div>

          {clones.length === 0 ? (
            <div className="rounded-lg border border-line bg-studio-900/50 p-8 text-center text-muted">
              <Music size={32} className="mx-auto text-faint mb-2" />
              <p className="text-sm">No saved clone voices found.</p>
              <p className="text-xs text-faint mt-1">Use the Cloning Station to shape and save custom character voices.</p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {clones.map((c) => (
                <div key={c.path} className="flex flex-col justify-between rounded-lg border border-line bg-studio-900 p-4">
                  <div>
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium text-ink">{c.name}</span>
                      <span className="text-[11px] text-faint font-mono">
                        {c.duration ? `${c.duration.toFixed(1)}s · ` : ""}{(c.size_bytes / 1024).toFixed(0)} KB
                      </span>
                    </div>
                    <p className="text-xs text-faint mt-0.5">Project / scope: {c.project_id}</p>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-line">
                    <button
                      type="button"
                      onClick={() => playClone(c.url)}
                      className="flex items-center gap-1.5 rounded-md border border-line bg-studio-950 px-3 py-1 text-xs text-ink hover:border-muted"
                    >
                      {playingCloneUrl === c.url ? <Pause size={14} /> : <Play size={14} />}
                      {playingCloneUrl === c.url ? "Pause" : "Listen"}
                    </button>

                    {roster.length > 0 ? (
                      <div className="flex items-center gap-1">
                        <select
                          id={`assign-${c.name}`}
                          className="rounded bg-studio-950 border border-line px-2 py-1 text-xs text-ink max-w-[120px]"
                        >
                          {roster.map((r) => (
                            <option key={r.name} value={r.name}>
                              {r.name}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() => {
                            const sel = document.getElementById(`assign-${c.name}`);
                            if (sel?.value) assignCloneToCharacter(c, sel.value);
                          }}
                          className="rounded border border-line bg-studio-950 px-2 py-1 text-xs text-muted hover:text-ink"
                        >
                          Assign
                        </button>
                      </div>
                    ) : null}

                    <button
                      type="button"
                      onClick={() => deleteClone(c)}
                      className="p-1 text-muted hover:text-accent"
                      title="Delete voice"
                    >
                      <Trash2 size={14} />
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
