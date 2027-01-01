"use client";

import { useEffect, useRef, useState } from "react";
import { Bubble, type Speaker } from "@/components/bubble";
import {
  type CallState,
  type ServerMessage,
  VoiceCallConnection,
} from "@/lib/voice-call";

type Line = { key: string; from: Speaker; text: string; note?: string };

const STATE_TEXT: Record<CallState, string> = {
  connecting: "Connecting… Please allow the microphone.",
  listening: "Listening",
  thinking: "Thinking…",
  speaking: "Speaking",
};
const STATE_COLOUR: Record<CallState, string> = {
  connecting: "bg-zinc-400",
  listening: "bg-green-600",
  thinking: "bg-amber-500",
  speaking: "bg-teal-600",
};

export function VoiceCall({ onClose }: { onClose: () => void }) {
  const [state, setState] = useState<CallState>("connecting");
  const [lines, setLines] = useState<Line[]>([]);
  const [partial, setPartial] = useState("");
  const [muted, setMuted] = useState(false);
  const [ended, setEnded] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const call = useRef<VoiceCallConnection | null>(null);
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let active = true;
    let patientLines = 0;

    function show(message: ServerMessage) {
      if (!active) return;
      if (message.type === "state") {
        setState(message.state);
      } else if (message.type === "patient") {
        setPartial(message.final ? "" : message.text);
        if (message.final) {
          const key = `patient-${patientLines++}`;
          setLines((old) => [...old, { key, from: "patient", text: message.text }]);
        }
      } else if (message.type === "receptionist") {
        const key = `receptionist-${message.id}`;
        setLines((old) => [...old, { key, from: "receptionist", text: message.text }]);
      } else if (message.type === "interrupted") {
        const key = `receptionist-${message.id}`;
        setLines((old) =>
          old.map((line) =>
            line.key === key ? { ...line, note: "(interrupted)" } : line,
          ),
        );
      }
    }

    const connection = new VoiceCallConnection({
      onMessage: show,
      onEnd: (reason) => {
        if (!active) return;
        setEnded(true);
        setPartial("");
        setProblem(reason);
      },
    });
    call.current = connection;
    // React runs effects twice in development. Starting a moment later avoids a second call.
    const start = window.setTimeout(() => void connection.start(), 0);
    const hangUp = () => connection.end();
    window.addEventListener("pagehide", hangUp);
    return () => {
      active = false;
      window.clearTimeout(start);
      window.removeEventListener("pagehide", hangUp);
      hangUp();
    };
  }, []);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [lines, partial]);

  function toggleMute() {
    call.current?.mute(!muted);
    setMuted(!muted);
  }

  return (
    <section
      aria-label="Voice call with the receptionist"
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <p role="status" className="flex items-center gap-2 font-medium">
        <span
          aria-hidden="true"
          className={`size-3 rounded-full ${ended ? "bg-zinc-400" : STATE_COLOUR[state]} ${
            ended ? "" : "motion-safe:animate-pulse"
          }`}
        />
        {ended ? "Call ended" : STATE_TEXT[state]}
        {muted && !ended && " (your microphone is muted)"}
      </p>

      <div
        ref={log}
        role="log"
        aria-label="Live transcript"
        tabIndex={0}
        className="flex min-h-64 flex-1 flex-col gap-3 overflow-y-auto rounded-xl border border-zinc-300 p-4 dark:border-zinc-700"
      >
        {lines.map((line) => (
          <Bubble key={line.key} from={line.from} text={line.text} note={line.note} />
        ))}
        {partial && (
          <div aria-live="off" className="flex flex-col opacity-70">
            <Bubble from="patient" text={partial} />
          </div>
        )}
      </div>

      {problem && (
        <p
          role="alert"
          className="rounded-lg bg-red-100 px-4 py-2 text-red-900 dark:bg-red-950 dark:text-red-100"
        >
          {problem}
        </p>
      )}

      <div className="flex gap-2">
        {ended ? (
          <button
            type="button"
            onClick={onClose}
            className="flex-1 rounded-lg bg-teal-800 px-5 py-3 font-medium text-white"
          >
            Back to chat
          </button>
        ) : (
          <>
            <button
              type="button"
              aria-pressed={muted}
              onClick={toggleMute}
              className="flex-1 rounded-lg border border-zinc-400 px-5 py-3 font-medium dark:border-zinc-600"
            >
              {muted ? "Unmute" : "Mute"}
            </button>
            <button
              type="button"
              onClick={() => call.current?.end()}
              className="flex-1 rounded-lg bg-red-700 px-5 py-3 font-medium text-white"
            >
              End call
            </button>
          </>
        )}
      </div>
      <p className="text-sm text-zinc-600 dark:text-zinc-400">
        Your voice is sent to Sarvam AI for processing. We do not record it. Calls
        end after 5 minutes.
      </p>
    </section>
  );
}
