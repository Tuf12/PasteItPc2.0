// Shared studio state for both shells. The page does not poll.
// /api/events tells it when to refetch the open scene, the tree,
// the player command, a preview, a take, or an export.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { getJSON, send } from "./api.js";

const EMPTY_STUDIO = {
  scene_title: "Untitled scene",
  model: null,
  queue: 0,
  switching: null,
  rendering_line: null,
  rendering_scene: null,
  audio_url: null,
  project_id: null,
  chapter_id: null,
  scene_id: null,
  mode: "write",
  player: null,
};

const SessionContext = createContext(null);

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("Session missing");
  return session;
}

export function SessionProvider({ children }) {
  const [studio, setStudio] = useState(EMPTY_STUDIO);
  const [projects, setProjects] = useState([]);
  const [tree, setTree] = useState(null);
  const [script, setScript] = useState(null);
  const [incoming, setIncoming] = useState(null);
  const [mode, setMode] = useState("write");
  const [playhead, setPlayhead] = useState(0);
  const [follow, setFollow] = useState(() => {
    try {
      return Boolean(JSON.parse(localStorage.getItem("pasteit-player") || "{}").follow);
    } catch {
      return false;
    }
  });
  const [jumpToken, setJumpToken] = useState(0);
  const [transport, setTransport] = useState(null);
  const audioApi = useRef(null);
  const pendingPlay = useRef(false);
  const onPlayer = useRef(() => {});
  const onPreview = useRef(() => {});
  const [preview, setPreview] = useState(null);
  const [assembly, setAssembly] = useState(null);
  const [exportNote, setExportNote] = useState(null);
  const onExport = useRef(() => {});
  const [station, setStation] = useState(null);
  const [takeNote, setTakeNote] = useState(null);
  const [rosterToken, setRosterToken] = useState(0);
  const onTake = useRef(() => {});

  const loadTree = useCallback(async (projectId) => {
    if (!projectId) {
      setTree(null);
      return;
    }
    setTree(await getJSON(`/api/projects/${projectId}/tree`));
  }, []);

  const refresh = useCallback(async ({ scriptToo = false } = {}) => {
    const next = { ...EMPTY_STUDIO, ...(await getJSON("/api/studio")) };
    setStudio(next);
    const listed = await getJSON("/api/projects");
    const projectList = listed.projects || [];
    setProjects(projectList);
    if (!next.project_id && projectList.length > 0) {
      await send("POST", `/api/projects/${projectList[0].id}/open`);
      return refresh({ scriptToo: true });
    }
    await loadTree(next.project_id);
    if (scriptToo && next.scene_id) {
      setScript(await getJSON(`/api/scenes/${next.scene_id}/script`));
    }
    if (!next.scene_id) setScript(null);
    return next;
  }, [loadTree]);

  useEffect(() => {
    refresh({ scriptToo: true }).catch(() => {});
  }, [refresh]);

  useEffect(() => {
    // Store and speech events are not applied here. They trigger a
    // refetch so the tab shows whatever the server committed.
    const source = new EventSource("/api/events");
    source.onmessage = (message) => {
      let payload = {};
      try {
        payload = JSON.parse(message.data || "{}");
      } catch {
        payload = {};
      }
      if (payload.type === "player") {
        onPlayer.current(payload);
        return;
      }
      if (payload.type === "preview") {
        onPreview.current(payload);
        return;
      }
      if (payload.type === "take") {
        onTake.current(payload);
        return;
      }
      if (payload.type === "export") {
        onExport.current(payload);
        return;
      }
      if (payload.type === "mode" && payload.mode) {
        setMode(payload.mode);
        return;
      }
      if (payload.type === "station") {
        if (payload.action === "close") {
          setStation(null);
          setTakeNote(null);
        } else {
          setStation(payload.character || "custom");
        }
        return;
      }
      if (payload.type === "clip" && payload.url) {
        playClip(payload.url, Boolean(payload.loop));
        return;
      }
      getJSON("/api/studio")
        .then(async (next) => {
          setStudio({ ...EMPTY_STUDIO, ...next });
          const listed = await getJSON("/api/projects");
          setProjects(listed.projects || []);
          if (next.project_id) setTree(await getJSON(`/api/projects/${next.project_id}/tree`));
          if (!next.scene_id) return;
          const scene = await getJSON(`/api/scenes/${next.scene_id}/script`);
          setIncoming(scene);
        })
        .catch(() => {});
    };
    return () => source.close();
  }, []);

  onPlayer.current = (payload) => {
    setTransport(payload);
    if ((payload.action === "next" || payload.action === "previous") && payload.chapter_id) {
      pendingPlay.current = true;
      loadPlayback("chapter", payload.chapter_id);
      return;
    }
    if ((payload.action === "next" || payload.action === "previous") && payload.scene_id && payload.assembly !== "project") {
      pendingPlay.current = true;
      focusScene(payload.scene_id);
    }
  };

  onTake.current = (payload) => setTakeNote(payload);
  onExport.current = (payload) => setExportNote(payload);

  function registerAudio(api) {
    audioApi.current = api;
  }

  const playClip = useCallback((url, loopClip = true) => {
    audioApi.current?.playClip?.(url, loopClip);
  }, []);

  const releaseClip = useCallback(() => {
    audioApi.current?.releaseClip?.();
  }, []);

  function seekToLine(line) {
    audioApi.current?.seekLine(line);
  }

  function jumpOnce() {
    setJumpToken((value) => value + 1);
  }

  async function loadPlayback(scope, chapterId) {
    if (!studio.project_id) return null;
    const data = await send("POST", `/api/projects/${studio.project_id}/playback`, {
      scope,
      chapter_id: chapterId || script?.chapter_id,
    });
    setAssembly(data);
    return data;
  }

  async function stepScene(direction) {
    if (assembly?.kind === "project") {
      audioApi.current?.chapterStep?.(direction);
      return;
    }
    if (assembly?.kind === "chapter") {
      const chapterId = direction === "previous" ? assembly.previous_chapter_id : assembly.next_chapter_id;
      if (!chapterId) return;
      pendingPlay.current = true;
      await loadPlayback("chapter", chapterId);
      return;
    }
    const sceneId = direction === "previous" ? script?.previous_scene_id : script?.next_scene_id;
    if (!sceneId) return;
    pendingPlay.current = true;
    await focusScene(sceneId);
  }

  onPreview.current = (payload) => setPreview(payload);

  function stopPreview() {
    audioApi.current?.stopPreview?.();
  }

  function speakSelection(text, line, loop) {
    if (!script?.scene_id || !(text || "").trim()) return Promise.resolve();
    return send("POST", `/api/scenes/${script.scene_id}/speak`, { text, line, loop });
  }

  function reportPlayer(body) {
    if (body?.action) {
      send("POST", "/api/player/control", body).catch(() => {});
      return;
    }
    send("POST", "/api/player", body).catch(() => {});
  }

  useEffect(() => {
    if (!pendingPlay.current || !(assembly?.url || script?.audio_url)) return;
    pendingPlay.current = false;
    audioApi.current?.play();
  }, [script, assembly]);

  async function focusScene(sceneId) {
    await send("POST", "/api/focus", { scene_id: sceneId });
    const scene = await getJSON(`/api/scenes/${sceneId}/script`);
    setScript(scene);
    setIncoming(null);
    setAssembly(null);
    await refresh();
  }

  async function openProject(projectId) {
    await send("POST", `/api/projects/${projectId}/open`);
    const next = await refresh();
    if (next.scene_id) setScript(await getJSON(`/api/scenes/${next.scene_id}/script`));
    else setScript(null);
  }

  async function createProject() {
    const project = await send("POST", "/api/projects", { title: "Untitled" });
    const chapter = await send("POST", `/api/projects/${project.id}/chapters`, { title: "Chapter 1" });
    const scene = await send("POST", `/api/projects/${project.id}/chapters/${chapter.id}/scenes`, {
      title: "Scene",
      draft: "",
    });
    await focusScene(scene.id);
  }

  async function createChapter() {
    if (!studio.project_id) return;
    const count = tree?.chapters?.length || 0;
    await send("POST", `/api/projects/${studio.project_id}/chapters`, { title: `Chapter ${count + 1}` });
    await refresh();
  }

  async function createScene() {
    if (!studio.project_id) return;
    const chapterId = studio.chapter_id || tree?.chapters?.[0]?.id;
    if (!chapterId) {
      await createChapter();
      return;
    }
    const scene = await send("POST", `/api/projects/${studio.project_id}/chapters/${chapterId}/scenes`, {
      title: "Scene",
      draft: "",
    });
    await focusScene(scene.id);
  }

  async function dropOnChapter(event, chapterId) {
    const sceneId = event.dataTransfer.getData("application/x-pasteit-scene");
    const draggedChapter = event.dataTransfer.getData("application/x-pasteit-chapter");
    if (sceneId) {
      const chapter = tree.chapters.find((item) => item.id === chapterId);
      await send("POST", `/api/scenes/${sceneId}/move`, {
        chapter_id: chapterId,
        position: chapter?.scenes?.length || 0,
      });
      await refresh();
      return;
    }
    if (draggedChapter && draggedChapter !== chapterId) {
      const ids = tree.chapters.map((item) => item.id).filter((id) => id !== draggedChapter);
      const index = ids.indexOf(chapterId);
      ids.splice(index, 0, draggedChapter);
      await send("POST", `/api/projects/${studio.project_id}/chapters/reorder`, { chapter_ids: ids });
      await refresh();
    }
  }

  async function renderScene() {
    if (!studio.scene_id) return;
    await send("POST", `/api/scenes/${studio.scene_id}/render`);
  }

  async function dropOnScene(event, chapterId, position) {
    const sceneId = event.dataTransfer.getData("application/x-pasteit-scene");
    if (!sceneId) return;
    await send("POST", `/api/scenes/${sceneId}/move`, { chapter_id: chapterId, position });
    await refresh();
  }

  const value = {
    studio,
    projects,
    tree,
    script,
    incoming,
    mode,
    setMode,
    focusScene,
    openProject,
    createProject,
    createChapter,
    createScene,
    renderScene,
    playhead,
    setPlayhead,
    follow,
    setFollow,
    jumpOnce,
    jumpToken,
    transport,
    registerAudio,
    seekToLine,
    stepScene,
    reportPlayer,
    preview,
    speakSelection,
    stopPreview,
    station,
    openStation: (char) => {
      setStation(char || "Narrator");
      setMode("voices");
    },
    closeStation: () => {
      setStation(null);
      setTakeNote(null);
    },
    takeNote,
    assembly,
    playScope: (scope) => {
      pendingPlay.current = true;
      return loadPlayback(scope, script?.chapter_id);
    },
    exportNote,
    playClip,
    releaseClip,
    rosterToken,
    bumpRoster: () => setRosterToken((value) => value + 1),
    dropOnChapter,
    dropOnScene,
  };

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}
