"use client";

import { useEffect, useState } from "react";

/** Counts from the moment the call is connected, when this first appears. */
export function CallTimer() {
  const [seconds, setSeconds] = useState(0);

  useEffect(() => {
    const started = performance.now();
    const timer = window.setInterval(
      () => setSeconds(Math.floor((performance.now() - started) / 1000)),
      250,
    );
    return () => window.clearInterval(timer);
  }, []);

  const shown = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  return (
    <span role="timer" aria-label="Call time" className="text-muted-foreground tabular-nums">
      {shown} of 5:00
    </span>
  );
}
