import { useCallback, useEffect, useState } from "react";

const PREFIX = "sentinel.favorites.";
const EVENT_NAME = "sentinel:favorites-updated";

export function readFavorites(username: string): string[] {
  if (!username) return [];
  try {
    const raw = window.localStorage.getItem(`${PREFIX}${username}`);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

export function writeFavorites(username: string, ids: string[]): void {
  if (!username) return;
  try {
    window.localStorage.setItem(`${PREFIX}${username}`, JSON.stringify(ids));
    window.dispatchEvent(new CustomEvent(EVENT_NAME, { detail: { username } }));
  } catch {
    /* storage unavailable */
  }
}

export function toggleFavorite(username: string, id: string): string[] {
  if (!username) return [];
  const current = readFavorites(username);
  const next = current.includes(id) ? current.filter((x) => x !== id) : [...current, id];
  writeFavorites(username, next);
  return next;
}

export function useFavorites(username: string) {
  const [favorites, setFavorites] = useState<string[]>(() => readFavorites(username));

  useEffect(() => {
    setFavorites(readFavorites(username));
    if (!username) return;
    const onUpdate = (e: Event) => {
      const detail = (e as CustomEvent<{ username?: string }>).detail;
      if (!detail?.username || detail.username === username) {
        setFavorites(readFavorites(username));
      }
    };
    const onStorage = (e: StorageEvent) => {
      if (e.key === `${PREFIX}${username}`) {
        setFavorites(readFavorites(username));
      }
    };
    window.addEventListener(EVENT_NAME, onUpdate);
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener(EVENT_NAME, onUpdate);
      window.removeEventListener("storage", onStorage);
    };
  }, [username]);

  const toggle = useCallback(
    (id: string) => {
      if (!username) return;
      setFavorites(toggleFavorite(username, id));
    },
    [username]
  );

  const isFavorite = useCallback((id: string) => favorites.includes(id), [favorites]);

  return { favorites, isFavorite, toggle };
}
