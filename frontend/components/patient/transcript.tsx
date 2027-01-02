"use client";

import { Fragment, useEffect, useRef } from "react";
import type { Line } from "@/hooks/use-voice-call";

/** The server sends this instead of the digits of a PIN. */
const HIDDEN_PIN = "[PIN]";

export function Transcript({ lines, partial }: { lines: Line[]; partial: string }) {
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [lines, partial]);

  return (
    <div
      ref={log}
      role="log"
      aria-label="Live transcript"
      tabIndex={0}
      className="flex h-52 w-full sm:h-64 flex-col gap-3 overflow-y-auto rounded-xl bg-muted p-4 text-left text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      {lines.length === 0 && !partial && (
        <p className="m-auto text-center text-muted-foreground">
          What you and the receptionist say will appear here.
        </p>
      )}
      {lines.map(({ key, ...line }) => (
        <Bubble key={key} {...line} />
      ))}
      {partial && (
        <div aria-live="off" className="flex flex-col opacity-70">
          <Bubble from="patient" text={partial} />
        </div>
      )}
    </div>
  );
}

function Bubble({ from, text, interrupted }: Omit<Line, "key">) {
  const isPatient = from === "patient";
  return (
    <p
      className={`max-w-[85%] rounded-2xl px-4 py-2 break-words whitespace-pre-wrap ${
        isPatient
          ? "self-end bg-primary text-primary-foreground"
          : "self-start border bg-card"
      }`}
    >
      <span className="sr-only">{isPatient ? "You: " : "Receptionist: "}</span>
      {text.split(HIDDEN_PIN).map((part, index) => (
        <Fragment key={index}>
          {index > 0 && (
            <>
              <span aria-hidden>••••</span>
              <span className="sr-only">hidden PIN</span>
            </>
          )}
          {part}
        </Fragment>
      ))}
      {interrupted && <span className="block text-xs italic">(interrupted)</span>}
    </p>
  );
}
