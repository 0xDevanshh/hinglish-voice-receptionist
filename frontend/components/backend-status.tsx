"use client";

import { useEffect, useState } from "react";

const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
const TIMEOUT_MS = 5000;

type Status = "checking" | "online" | "offline";

const DOT_COLOR: Record<Status, string> = {
  checking: "bg-zinc-400",
  online: "bg-green-600",
  offline: "bg-red-600",
};

async function isBackendOnline(signal: AbortSignal): Promise<boolean> {
  try {
    const response = await fetch(`${API_URL}/health`, {
      signal: AbortSignal.any([signal, AbortSignal.timeout(TIMEOUT_MS)]),
    });
    if (!response.ok) return false;
    const body: { status?: string } = await response.json();
    return body.status === "ok";
  } catch {
    return false;
  }
}

export function BackendStatus() {
  const [status, setStatus] = useState<Status>("checking");

  useEffect(() => {
    const controller = new AbortController();

    isBackendOnline(controller.signal).then((online) => {
      if (!controller.signal.aborted) setStatus(online ? "online" : "offline");
    });

    return () => controller.abort();
  }, []);

  return (
    <p role="status" className="flex items-center gap-2">
      <span
        aria-hidden="true"
        className={`size-2.5 rounded-full ${DOT_COLOR[status]}`}
      />
      <span>
        Backend: <strong>{status}</strong>
      </span>
    </p>
  );
}
