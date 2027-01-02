"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  type CallState,
  type PinState,
  type SavedBooking,
  type ServerMessage,
  VoiceCallConnection,
} from "@/lib/voice-call";

export type Line = {
  key: string;
  from: "patient" | "receptionist";
  text: string;
  interrupted?: boolean;
};

const NO_PIN: PinState = { open: false, digits: "", check: false };

/** The state of one call at a time, for the page to show. */
export function useVoiceCall(onBooked: (booking: SavedBooking) => void) {
  const [phase, setPhase] = useState<"idle" | "active" | "ended">("idle");
  const [state, setState] = useState<CallState>("connecting");
  const [lines, setLines] = useState<Line[]>([]);
  const [partial, setPartial] = useState("");
  const [muted, setMuted] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [bookings, setBookings] = useState<SavedBooking[]>([]);
  const [pin, setPin] = useState(NO_PIN);
  const call = useRef<VoiceCallConnection | null>(null);
  const shown = useRef(new Set<string>());

  useEffect(() => {
    const hangUp = () => call.current?.end();
    window.addEventListener("pagehide", hangUp);
    return () => {
      window.removeEventListener("pagehide", hangUp);
      hangUp();
    };
  }, []);

  function start() {
    if (call.current?.active) return;
    setPhase("active");
    setState("connecting");
    setLines([]);
    setPartial("");
    setMuted(false);
    setProblem(null);
    setPin(NO_PIN);

    let count = 0;
    const show = (message: ServerMessage) => {
      switch (message.type) {
        case "state":
          return setState(message.state);
        case "patient": {
          setPartial(message.final ? "" : message.text);
          if (!message.final) return;
          const key = `patient-${count++}`;
          return setLines((old) => [...old, { key, from: "patient", text: message.text }]);
        }
        case "receptionist": {
          const key = `receptionist-${message.id}`;
          return setLines((old) => [
            ...old,
            { key, from: "receptionist", text: message.text },
          ]);
        }
        case "interrupted":
          return setLines((old) =>
            old.map((line) =>
              line.key === `receptionist-${message.id}`
                ? { ...line, interrupted: true }
                : line,
            ),
          );
        case "pin":
          return setPin({ open: message.open, digits: message.digits, check: message.check });
        case "booked":
          if (shown.current.has(message.id)) return;
          shown.current.add(message.id);
          setBookings((old) => [message, ...old]);
          return onBooked(message);
      }
    };
    const connection = new VoiceCallConnection({
      onMessage: show,
      onEnd: (reason) => {
        setPhase("ended");
        setPartial("");
        setProblem(reason);
        setPin(NO_PIN);
      },
    });
    call.current = connection;
    void connection.start();
  }

  function toggleMute() {
    call.current?.mute(!muted);
    setMuted(!muted);
  }

  const sendPin = useCallback((digits: string) => call.current?.sendPin(digits), []);
  const sendTyping = useCallback(() => call.current?.sendTyping(), []);
  const end = useCallback(() => call.current?.end(), []);
  const isActive = useCallback(() => call.current?.active ?? false, []);

  return {
    phase,
    state,
    lines,
    partial,
    muted,
    problem,
    bookings,
    pin,
    start,
    end,
    toggleMute,
    sendPin,
    sendTyping,
    isActive,
  };
}
