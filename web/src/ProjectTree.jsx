// Chapters and scenes for the open project. onPick closes the phone drawer.
import { useSession } from "./session.jsx";

export default function ProjectTree({ onPick }) {
  const session = useSession();
  const { projects, tree, studio } = session;

  if (!studio.project_id) {
    if (projects.length === 0) {
      return (
        <div className="flex flex-1 flex-col">
          <p className="px-4 py-3 text-sm text-muted">No project yet.</p>
          <button type="button" className="mx-4 rounded-md border border-line px-3 py-2 text-sm text-ink" onClick={session.createProject}>
            New project
          </button>
        </div>
      );
    }
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        <label className="px-4 pt-3 text-xs font-medium tracking-wide text-faint">
          Project
          <select
            className="mt-2 block w-full rounded-md border border-line bg-studio-900 px-2 py-1.5 text-sm text-ink"
            value=""
            onChange={(event) => session.openProject(event.target.value)}
          >
            <option value="" disabled>Select a project...</option>
            {projects.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        </label>
        <div className="flex flex-1 items-center justify-center p-4">
          <p className="text-center text-sm text-muted">Select a project above to open it.</p>
        </div>
        <div className="border-t border-line p-3">
          <button type="button" className="rounded-md border border-line px-3 py-1.5 text-xs text-muted hover:text-ink" onClick={session.createProject}>
            New project
          </button>
        </div>
      </div>
    );
  }

  const project = projects.find((item) => item.id === studio.project_id);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <label className="px-4 pt-3 text-xs font-medium tracking-wide text-faint">
        Project
        <select
          className="mt-2 block w-full rounded-md border border-line bg-studio-900 px-2 py-1.5 text-sm text-ink"
          value={studio.project_id}
          onChange={(event) => session.openProject(event.target.value)}
        >
          {projects.map((item) => (
            <option key={item.id} value={item.id}>
              {item.title}
            </option>
          ))}
        </select>
      </label>
      <div className="min-h-0 flex-1 overflow-auto py-2">
        {(tree?.chapters || []).map((chapter) => (
          <section
            key={chapter.id}
            onDragOver={(event) => event.preventDefault()}
            onDrop={(event) => session.dropOnChapter(event, chapter.id)}
          >
            <h3
              draggable
              onDragStart={(event) => event.dataTransfer.setData("application/x-pasteit-chapter", chapter.id)}
              className="cursor-grab px-4 py-1 text-xs font-medium tracking-wide text-faint"
            >
              {chapter.title}
            </h3>
            <ul>
              {chapter.scenes.map((scene) => (
                <li key={scene.id}>
                  <button
                    type="button"
                    draggable
                    onDragStart={(event) => {
                      event.stopPropagation();
                      event.dataTransfer.setData("application/x-pasteit-scene", scene.id);
                      event.dataTransfer.setData("application/x-pasteit-scene-chapter", chapter.id);
                    }}
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={(event) => {
                      event.preventDefault();
                      event.stopPropagation();
                      session.dropOnScene(event, chapter.id, scene.position);
                    }}
                    onClick={() => {
                      session.focusScene(scene.id);
                      onPick?.();
                    }}
                    className={`block w-full px-4 py-1.5 text-left text-sm ${
                      scene.id === studio.scene_id ? "text-accent" : "text-ink"
                    }`}
                  >
                    {scene.title}
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
      <div className="flex gap-2 border-t border-line p-3">
        <button type="button" className="rounded-md border border-line px-2 py-1 text-xs text-muted" onClick={session.createChapter}>
          Chapter
        </button>
        <button type="button" className="rounded-md border border-line px-2 py-1 text-xs text-muted" onClick={session.createScene}>
          Scene
        </button>
      </div>
      <p className="sr-only">{project?.title}</p>
    </div>
  );
}
