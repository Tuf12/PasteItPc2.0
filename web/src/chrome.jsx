// Chrome shared by the desktop and phone shells: mode tabs, the model
// pill, and the player dock. The dock drives an <audio> element and
// reports position back so a companion tool sees the same playhead.
import { useEffect, useRef, useState } from "react";
import { Pause, Play, Volume2, VolumeX } from "lucide-react";
import { useSession } from "./session.jsx";

export const MODES = [
  { id: "write", label: "Write", hint: "The script will go here." },
  { id: "cast", label: "Cast", hint: "The cast is the roster: assign voices to characters." },
  { id: "voices", label: "Voice Studio", hint: "Voice studio: audition, shape, and clone voices in the library." },
  { id: "listen", label: "Listen", hint: "The line being spoken will be marked here." },
];

export function modeById(mode) {
  return MODES.find((item) => item.id === mode) ?? MODES[0];
}

export function ModelPill({ studio }) {
  const modelLabel = studio.model || "No model";
  const waiting = Number.isFinite(studio.queue) ? studio.queue : 0;
  const switching = studio.switching ? `switching to ${studio.switching}` : "";
  return (
    <p className="shrink-0 rounded-full border border-line px-3 py-1 text-xs text-muted">
      {modelLabel}
      {switching ? (
        <>
          <span className="px-1.5 text-faint">·</span>
          {switching}
        </>
      ) : null}
      <span className="px-1.5 text-faint">·</span>
      {waiting} waiting
    </p>
  );
}

export function SceneTitle({ title }) {
  return (
    <div className="flex min-w-0 items-baseline gap-3">
      <span className="shrink-0 text-xs font-medium tracking-wide text-faint">PasteIt</span>
      <h1 className="truncate text-sm font-medium">{title}</h1>
    </div>
  );
}

export function ModeNav({ mode, onMode, layout }) {
  const bottom = layout === "bottom";
  return (
    <nav className={bottom ? "flex border-t border-line pb-[env(safe-area-inset-bottom)]" : "flex gap-1 border-b border-line px-3"}>
      {MODES.map((item) => {
        const active = item.id === mode;
        return (
          <button
            key={item.id}
            type="button"
            aria-current={active ? "page" : undefined}
            onClick={() => onMode(item.id)}
            className={
              bottom
                ? `flex-1 py-3 text-sm ${active ? "text-accent" : "text-muted"}`
                : `border-b-2 px-3 py-2 text-sm ${active ? "border-accent text-ink" : "border-transparent text-muted"}`
            }
          >
            {item.label}
          </button>
        );
      })}
    </nav>
  );
}

export function EmptyTree() {
  return <p className="px-4 py-3 text-sm text-muted">No project yet.</p>;
}

export function EmptyCast() {
  return <p className="px-4 py-3 text-sm text-muted">No characters yet.</p>;
}

export function EmptyCenter({ mode }) {
  if (mode === "cast") {
    return (
      <main className="min-h-0 flex-1 overflow-auto">
        <EmptyCast />
      </main>
    );
  }
  return (
    <main className="flex min-h-0 flex-1 items-center justify-center px-6">
      <p className="text-center text-sm text-muted">{modeById(mode).hint}</p>
    </main>
  );
}

const RATES = [0.8, 1.0, 1.25, 1.5];
const PLAYER_KEY = "pasteit-player";

function loadPlayerPrefs() {
  try {
    return JSON.parse(localStorage.getItem(PLAYER_KEY) || "{}");
  } catch {
    return {};
  }
}

function formatClock(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const minutes = Math.floor(total / 60);
  const remain = total % 60;
  return `${minutes}:${String(remain).padStart(2, "0")}`;
}

export function Dock() {
  const {
    script,
    assembly,
    preview,
    stepScene,
    playhead,
    setPlayhead,
    follow,
    setFollow,
    jumpOnce,
    transport,
    registerAudio,
    reportPlayer,
  } = useSession();
  const audioRef = useRef(null);
  const prefs = useRef(loadPlayerPrefs());
  const [duration, setDuration] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [drag, setDrag] = useState(null);
  const [rate, setRate] = useState(prefs.current.rate || 1);
  const [loop, setLoop] = useState(Boolean(prefs.current.loop));
  const [volume, setVolume] = useState(prefs.current.volume ?? 1);
  const [muted, setMuted] = useState(Boolean(prefs.current.muted));
  const reported = useRef(0);
  const sceneHold = useRef({ url: "", time: 0, resume: false });
  const nextPreview = useRef("");
  const restoreRef = useRef(() => {});
  const bedRef = useRef(null);
  const gainRef = useRef(null);
  const ctxRef = useRef(null);
  const url = assembly?.url || script?.audio_url || "";
  const bedUrl = assembly ? "" : script?.bed_url || "";
  const marks = assembly ? [] : script?.timeline?.segments || [];
  const chapters = assembly?.chapters || [];

  useEffect(() => {
    localStorage.setItem(PLAYER_KEY, JSON.stringify({ rate, loop, volume, muted, follow }));
  }, [rate, loop, volume, muted, follow]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio) return undefined;
    if (audio.dataset.preview === "1") return undefined;
    audio.playbackRate = rate;
    audio.loop = loop;
    audio.volume = muted ? 0 : volume;
    return undefined;
  }, [rate, loop, volume, muted, url]);

  useEffect(() => {
    const speech = audioRef.current;
    const bed = bedRef.current;
    if (!speech || !bed || !bedUrl) return undefined;
    const Context = window.AudioContext || window.webkitAudioContext;
    if (Context && !ctxRef.current) {
      const ctx = new Context();
      ctxRef.current = ctx;
      const speechNode = ctx.createMediaElementSource(speech);
      const bedNode = ctx.createMediaElementSource(bed);
      const gain = ctx.createGain();
      speechNode.connect(ctx.destination);
      bedNode.connect(gain);
      gain.connect(ctx.destination);
      gainRef.current = gain;
    }
    ctxRef.current?.resume().catch(() => {});
    bed.loop = true;
    return undefined;
  }, [bedUrl]);

  useEffect(() => {
    registerAudio({
      play: () => audioRef.current?.play(),
      pause: () => audioRef.current?.pause(),
      seek: (time) => {
        if (audioRef.current) audioRef.current.currentTime = Math.max(0, time);
      },
      seekLine: (line) => {
        const segment = marks.find((item) => item.line === line);
        if (!segment || !audioRef.current) return;
        audioRef.current.currentTime = segment.start || 0;
        audioRef.current.play();
      },
      stopPreview: () => restoreRef.current(),
      chapterStep: (direction) => {
        const audio = audioRef.current;
        if (!audio) return;
        const points = chapters.map((chapter) => chapter.start || 0);
        const now = audio.currentTime || 0;
        const target =
          direction === "next"
            ? points.find((point) => point > now + 0.25)
            : [...points].reverse().find((point) => point < now - 0.25);
        if (target == null) return;
        audio.currentTime = target;
      },
      playClip: (url, loopClip = true) => {
        const audio = audioRef.current;
        if (!audio || !url) return;
        if (audio.dataset.preview !== "1") {
          sceneHold.current = {
            url: script?.audio_url || "",
            time: audio.currentTime || 0,
            resume: !audio.paused,
          };
        }
        audio.pause();
        audio.dataset.preview = "1";
        audio.loop = Boolean(loopClip);
        audio.src = url;
        audio.play().catch(() => {});
      },
      releaseClip: () => restoreRef.current(),
    });
  });

  useEffect(() => {
    if (!preview || preview.status !== "done" || !preview.url) return;
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.dataset.preview === "1" && preview.loop) {
      nextPreview.current = preview.url;
      return;
    }
    if (!audio.dataset.preview) {
      sceneHold.current = {
        url: script?.audio_url || "",
        time: audio.currentTime || 0,
        resume: !audio.paused,
      };
    }
    audio.pause();
    audio.dataset.preview = "1";
    audio.loop = Boolean(preview.loop);
    audio.src = preview.url;
    audio.play().catch(() => {});
  }, [preview]);

  function restoreScene() {
    const audio = audioRef.current;
    if (!audio || audio.dataset.preview !== "1") return;
    delete audio.dataset.preview;
    const held = sceneHold.current;
    audio.loop = loop;
    audio.src = held.url || undefined;
    const resume = () => {
      if (held.time) audio.currentTime = held.time;
      if (held.resume) audio.play().catch(() => {});
    };
    if (held.url) audio.addEventListener("loadedmetadata", resume, { once: true });
    else if (held.resume) audio.play().catch(() => {});
  }
  restoreRef.current = restoreScene;

  useEffect(() => {
    if (!transport?.seq) return;
    const audio = audioRef.current;
    if (!audio) return;
    const action = transport.action;
    if (action === "play") audio.play();
    if (action === "pause") audio.pause();
    if (action === "seek" || ((action === "next" || action === "previous") && transport.assembly === "project")) {
      audio.currentTime = Math.max(0, Number(transport.time) || 0);
    }
    if (action === "back" || action === "forward") {
      const step = Number(transport.seconds) || 5;
      const next = audio.currentTime + (action === "back" ? -step : step);
      audio.currentTime = Math.min(Math.max(0, next), audio.duration || next);
    }
    if (action === "rate") setRate(Number(transport.rate) || 1);
    if (action === "loop") setLoop(Boolean(transport.loop));
  }, [transport]);

  useEffect(() => {
    const title = script?.title || "Untitled scene";
    const album = script?.project_title || "PasteIt";
    if (!("mediaSession" in navigator)) return;
    navigator.mediaSession.metadata = new MediaMetadata({
      title: assembly?.kind === "chapter" ? chapters[0]?.title || title : title,
      artist: "PasteIt Studio",
      album,
    });
    const audio = audioRef.current;
    const seekBy = (delta) => {
      if (!audio) return;
      const next = audio.currentTime + delta;
      audio.currentTime = Math.min(Math.max(0, next), audio.duration || next);
    };
    try {
      navigator.mediaSession.setActionHandler("play", () => audio?.play());
      navigator.mediaSession.setActionHandler("pause", () => audio?.pause());
      navigator.mediaSession.setActionHandler("seekbackward", (details) => seekBy(-(details.seekOffset || 5)));
      navigator.mediaSession.setActionHandler("seekforward", (details) => seekBy(details.seekOffset || 5));
      navigator.mediaSession.setActionHandler("previoustrack", () => stepScene("previous"));
      navigator.mediaSession.setActionHandler("nexttrack", () => stepScene("next"));
    } catch {
      /* Some browsers reject a handler they do not support. */
    }
  }, [script?.title, script?.project_title, assembly?.kind, chapters, stepScene]);

  function onTime() {
    // Position is reported about once a second. The playhead used for
    // follow-along updates on every tick when this is a single scene.
    const audio = audioRef.current;
    if (!audio) return;
    if (!assembly) setPlayhead(audio.currentTime || 0);
    setDuration(audio.duration || 0);
    syncBed(false);
    const now = Date.now();
    if (now - reported.current < 1000) return;
    reported.current = now;
    reportPlayer({
      scene_id: script?.scene_id || null,
      playing: !audio.paused,
      time: audio.currentTime || 0,
      duration: audio.duration || 0,
      rate,
      loop,
      volume,
      muted,
      follow,
      assembly: assembly?.kind || "scene",
      chapter_id: assembly?.chapter_id || script?.chapter_id || null,
    });
  }

  function bedLevel(time) {
    const dipped = 10 ** (-(Number(script?.duck_db) || 6) / 20);
    const release = (Number(script?.duck_release_ms) || 200) / 1000;
    let level = 1;
    for (const mark of marks) {
      const start = mark.start || 0;
      const end = mark.end || start;
      if (time >= start && time <= end) return dipped;
      if (time > end && time < end + release) {
        const along = (time - end) / release;
        level = Math.min(level, dipped + (1 - dipped) * along);
      }
    }
    return level;
  }

  function syncBed(starting) {
    const audio = audioRef.current;
    const bed = bedRef.current;
    if (!audio || !bed || !bedUrl) {
      bed?.pause();
      return;
    }
    const gain = gainRef.current;
    if (gain) gain.gain.value = bedLevel(audio.currentTime || 0);
    if (bed.duration && Math.abs((audio.currentTime % bed.duration) - bed.currentTime) > 0.35) {
      bed.currentTime = audio.currentTime % bed.duration;
    }
    if (starting || !audio.paused) bed.play().catch(() => {});
    else bed.pause();
  }

  function releaseScrub(event) {
    const time = Number(event.target.value);
    setDrag(null);
    if (audioRef.current) audioRef.current.currentTime = time;
    setPlayhead(time);
  }

  const shown = drag ?? playhead;
  const ready = Boolean(url);

  return (
    <footer className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3">
      <audio
        ref={audioRef}
        src={url || undefined}
        preload="metadata"
        onTimeUpdate={onTime}
        onPlay={() => {
          setPlaying(true);
          syncBed(true);
        }}
        onPause={() => {
          setPlaying(false);
          bedRef.current?.pause();
        }}
        onEnded={() => {
          const audio = audioRef.current;
          if (!audio || audio.dataset.preview !== "1") return;
          if (audio.loop && nextPreview.current) {
            const nextUrl = nextPreview.current;
            nextPreview.current = "";
            audio.src = nextUrl;
            audio.play().catch(() => {});
            return;
          }
          if (audio.loop) return;
          restoreScene();
        }}
        onLoadedMetadata={onTime}
      />
      <audio ref={bedRef} src={bedUrl || undefined} loop preload="auto" />
      <DockButton
        label={playing ? "Pause" : "Play"}
        disabled={!ready}
        onClick={() => (playing ? audioRef.current?.pause() : audioRef.current?.play())}
      >
        {playing ? <Pause size={16} /> : <Play size={16} />}
      </DockButton>
      <DockButton label="Back 5 seconds" disabled={!ready} onClick={() => nudge(audioRef, -5)}>
        −5s
      </DockButton>
      <DockButton label="Forward 5 seconds" disabled={!ready} onClick={() => nudge(audioRef, 5)}>
        +5s
      </DockButton>
      <label className="relative flex min-w-40 flex-1 items-center">
        <span className="sr-only">Scrub</span>
        <input
          type="range"
          min="0"
          max={duration || 0}
          step="0.1"
          value={Math.min(shown, duration || 0)}
          disabled={!ready}
          onPointerDown={() => setDrag(playhead)}
          onInput={(event) => setDrag(Number(event.target.value))}
          onPointerUp={releaseScrub}
          onChange={() => {}}
          className="w-full"
        />
        <span className="pointer-events-none absolute inset-0">
          {chapters.map((chapter) => {
            if (!duration) return null;
            const left = `${Math.min(100, ((chapter.start || 0) / duration) * 100)}%`;
            return (
              <button
                key={chapter.id}
                type="button"
                className="pointer-events-auto absolute top-1/2 h-4 w-0.5 -translate-y-1/2 bg-ink"
                style={{ left }}
                aria-label={chapter.title || "Chapter"}
                onClick={() => {
                  if (audioRef.current) audioRef.current.currentTime = chapter.start || 0;
                }}
              />
            );
          })}
          {marks.map((mark) => {
            if (!duration || !mark.line) return null;
            const left = `${Math.min(100, ((mark.start || 0) / duration) * 100)}%`;
            return (
              <button
                key={`${mark.line}-${mark.start}`}
                type="button"
                className="pointer-events-auto absolute top-1/2 h-3 w-0.5 -translate-y-1/2 bg-accent"
                style={{ left }}
                aria-label={`Line ${mark.line}`}
                onClick={() => {
                  if (audioRef.current) audioRef.current.currentTime = mark.start || 0;
                }}
              />
            );
          })}
        </span>
      </label>
      <span className="text-xs tabular-nums text-muted">
        {formatClock(shown)} / {formatClock(duration)}
      </span>
      <label className="text-xs text-faint">
        <span className="sr-only">Speed</span>
        <select
          value={rate}
          onChange={(event) => setRate(Number(event.target.value))}
          className="bg-transparent"
        >
          {RATES.map((item) => (
            <option key={item} value={item}>
              {item.toFixed(item === 1 ? 1 : 2)}×
            </option>
          ))}
        </select>
      </label>
      <DockButton label={loop ? "Scene loop on" : "Scene loop off"} pressed={loop} onClick={() => setLoop((value) => !value)}>
        Loop
      </DockButton>
      <DockButton label={muted ? "Unmute" : "Mute"} onClick={() => setMuted((value) => !value)}>
        {muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
      </DockButton>
      <label className="flex items-center gap-1 text-xs text-muted">
        <span className="sr-only">Volume</span>
        <input
          type="range"
          min="0"
          max="1"
          step="0.05"
          value={muted ? 0 : volume}
          onChange={(event) => {
            setMuted(false);
            setVolume(Number(event.target.value));
          }}
          className="w-16"
        />
      </label>
      <DockButton label={follow ? "Follow the line on" : "Follow the line off"} pressed={follow} onClick={() => setFollow((value) => !value)}>
        Follow
      </DockButton>
      <DockButton label="Jump to the spoken line" onClick={jumpOnce}>
        Jump
      </DockButton>
    </footer>
  );
}

function nudge(audioRef, delta) {
  const audio = audioRef.current;
  if (!audio) return;
  const next = (audio.currentTime || 0) + delta;
  audio.currentTime = Math.min(Math.max(0, next), audio.duration || next);
}

function DockButton({ label, children, disabled = false, onClick, pressed = false }) {
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
      className="rounded-md border border-line px-2.5 py-1.5 text-xs text-muted disabled:opacity-40"
    >
      {children}
    </button>
  );
}
