import { useCallback, useSyncExternalStore } from "react";

const KEY = "testhub.currentProject";
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** The project shown in the sidebar switcher, remembered across reloads. */
export function useCurrentProjectId(): [string | null, (id: string | null) => void] {
  const value = useSyncExternalStore(subscribe, () => localStorage.getItem(KEY));
  const set = useCallback((id: string | null) => {
    if (id) localStorage.setItem(KEY, id);
    else localStorage.removeItem(KEY);
    listeners.forEach((l) => l());
  }, []);
  return [value, set];
}
