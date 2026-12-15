import { useSyncExternalStore } from "react";

export type NavViewId =
  | "spacecraft"
  | "crew"
  | "cognition"
  | "journal"
  | "predictions"
  | "timeline"
  | "inference"
  | "experiments"
  | "memory"
  | "neural";

export interface WorkspaceState {
  activeView: NavViewId;
  inspectorOpen: boolean;
  timelineDrawerOpen: boolean;
  selectedComponentId: string | null;
  selectedEventId: string | null;
  playbackMode: boolean;
  playbackIndex: number;
}

const STORAGE_KEY = "asl.workspace.prefs";

function loadInitial(): WorkspaceState {
  const fallback: WorkspaceState = {
    activeView: "spacecraft",
    inspectorOpen: true,
    timelineDrawerOpen: false,
    selectedComponentId: "habitat",
    selectedEventId: null,
    playbackMode: false,
    playbackIndex: 0,
  };
  if (typeof window === "undefined") {
    return fallback;
  }
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw) as Partial<WorkspaceState>;
    return {
      ...fallback,
      activeView: parsed.activeView ?? fallback.activeView,
      inspectorOpen: parsed.inspectorOpen ?? fallback.inspectorOpen,
      timelineDrawerOpen: parsed.timelineDrawerOpen ?? fallback.timelineDrawerOpen,
    };
  } catch {
    return fallback;
  }
}

let state: WorkspaceState = loadInitial();
const listeners = new Set<() => void>();

function update(patch: Partial<WorkspaceState>): void {
  state = { ...state, ...patch };
  if (typeof window !== "undefined") {
    try {
      window.localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          activeView: state.activeView,
          inspectorOpen: state.inspectorOpen,
          timelineDrawerOpen: state.timelineDrawerOpen,
        }),
      );
    } catch {
      // Ignore persistence write errors.
    }
  }
  for (const listener of listeners) {
    listener();
  }
}

export const workspaceStore = {
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => listeners.delete(listener);
  },
  getSnapshot(): WorkspaceState {
    return state;
  },
  setView(activeView: NavViewId): void {
    update({ activeView });
  },
  toggleInspector(): void {
    update({ inspectorOpen: !state.inspectorOpen });
  },
  toggleTimelineDrawer(): void {
    update({ timelineDrawerOpen: !state.timelineDrawerOpen });
  },
  selectComponent(selectedComponentId: string | null): void {
    update({ selectedComponentId, inspectorOpen: true });
  },
  selectEvent(selectedEventId: string | null): void {
    update({ selectedEventId });
  },
  enterPlayback(playbackIndex: number): void {
    update({ playbackMode: true, playbackIndex });
  },
  setPlaybackIndex(playbackIndex: number): void {
    update({ playbackIndex });
  },
  exitPlayback(): void {
    update({ playbackMode: false });
  },
};

export function useWorkspaceState(): WorkspaceState {
  return useSyncExternalStore(workspaceStore.subscribe, workspaceStore.getSnapshot);
}
