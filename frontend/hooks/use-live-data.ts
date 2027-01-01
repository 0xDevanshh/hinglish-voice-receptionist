"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  type ApiRequest,
  callApi,
  errorMessage,
  onChange,
} from "@/lib/client-api";

const REFRESH_MS = 15_000;

type Loaded<T> = { key: string; data?: T; error?: string; at?: number };

/**
 * Keeps data fresh: every 15 seconds, after a change, and when the tab is opened again.
 * It stops while the tab is hidden, because constant requests keep the database awake.
 * The old data stays on the screen until the new data arrives, so nothing flickers.
 */
export function useLiveData<T>(request: ApiRequest | null, initial?: T) {
  const key = request ? JSON.stringify(request) : "";
  const [loaded, setLoaded] = useState<Loaded<T>>({
    key: initial === undefined ? "" : key,
    data: initial,
  });
  const newest = useRef(0);
  const lastAsked = useRef(0);
  const loadedKey = useRef(loaded.key);

  const refresh = useCallback(
    async (background = false) => {
      if (!key) return;
      const number = ++newest.current;
      lastAsked.current = Date.now();
      let next: Partial<Loaded<T>>;
      try {
        const data = await callApi<T>(JSON.parse(key), { background });
        next = { data, error: undefined, at: Date.now() };
      } catch (error) {
        next = { error: errorMessage(error) };
      }
      // A slow answer must not replace a newer one.
      if (number !== newest.current) return;
      loadedKey.current = key;
      setLoaded((current) => ({
        // After a failed refresh keep the old data, unless it belongs to other filters.
        ...(current.key === key ? current : {}),
        ...next,
        key,
      }));
    },
    [key],
  );

  useEffect(() => {
    newest.current++; // Ignore answers for earlier filters that are still on their way.
    if (!key) return;
    // The server already sent the first data. Next.js keeps visited pages in the background,
    // so when one is shown again its data may be old.
    const isFirstTime = loadedKey.current === key && lastAsked.current === 0;
    if (isFirstTime) lastAsked.current = Date.now();
    else void refresh();

    const tick = () => {
      const due = Date.now() - lastAsked.current >= REFRESH_MS - 500;
      if (!document.hidden && due) void refresh(true);
    };
    const timer = setInterval(tick, REFRESH_MS);
    document.addEventListener("visibilitychange", tick);
    const stopListening = onChange(() => void refresh());
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", tick);
      stopListening();
    };
  }, [key, refresh]);

  const isCurrent = loaded.key === key;
  return {
    data: key ? loaded.data : undefined,
    error: isCurrent ? loaded.error : undefined,
    updatedAt: loaded.at,
    isLoading: Boolean(key) && !isCurrent,
    refresh,
  };
}
