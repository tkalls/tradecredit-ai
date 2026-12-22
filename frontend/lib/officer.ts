"use client";

import { useSyncExternalStore } from "react";

// shortcut: a name typed in the browser proves nothing, replace it with a login when there is one
const KEY = "acting-as";
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function useOfficer(): [string, (name: string) => void] {
  const name = useSyncExternalStore(
    subscribe,
    () => localStorage.getItem(KEY) ?? "",
    () => "",
  );
  const save = (next: string) => {
    localStorage.setItem(KEY, next);
    for (const listener of listeners) listener();
  };
  return [name, save];
}
