"use client";

import { CircleAlert, Mic, MicOff, Phone, PhoneOff } from "lucide-react";
import { useEffect, useRef } from "react";
import { useCall } from "@/components/patient/call-provider";
import { CallTimer } from "@/components/patient/call-timer";
import { PinPad } from "@/components/patient/pin-pad";
import { Transcript } from "@/components/patient/transcript";
import { VoiceOrb } from "@/components/patient/voice-orb";
import { Button } from "@/components/ui/button";
import type { CallState } from "@/lib/voice-call";

const STATE_TEXT: Record<CallState, string> = {
  connecting: "Connecting… Please allow the microphone.",
  listening: "Listening… Please speak.",
  thinking: "Thinking…",
  speaking: "Speaking",
};

/** Anyone can call. The receptionist asks for a PIN before it shows or saves anything. */
export function CallPanel() {
  const call = useCall();
  const { phase, state, muted, pin } = call;
  const active = phase === "active";
  const panel = useRef<HTMLElement>(null);

  // On a phone, this keeps "End call" on the screen when the transcript appears.
  useEffect(() => {
    if (active) panel.current?.scrollIntoView({ block: "nearest" });
  }, [active, pin.open]);

  return (
    <section
      ref={panel}
      id="call"
      aria-labelledby="call-title"
      className="flex w-full flex-col items-center scroll-my-2 gap-5 rounded-3xl border bg-card p-5 text-center shadow-sm sm:p-8"
    >
      <h2 id="call-title" className="sr-only">
        Voice call with the receptionist
      </h2>
      {active && pin.open ? (
        <PinPad heard={pin} onSend={call.sendPin} onTyping={call.sendTyping} />
      ) : (
        <VoiceOrb state={active ? state : phase === "ended" ? "ended" : "idle"} muted={muted} />
      )}

      <div className="flex min-h-12 flex-col items-center gap-1">
        <p role="status" className="font-medium">
          {phase === "idle" && "Our AI receptionist is ready"}
          {phase === "ended" && "Call ended"}
          {active && STATE_TEXT[state]}
          {active && muted && " (your microphone is muted)"}
        </p>
        {active && state !== "connecting" ? (
          <CallTimer />
        ) : (
          phase === "idle" && (
            <p className="text-sm text-muted-foreground">
              No login needed. Hindi, English or a mix of both.
            </p>
          )
        )}
      </div>

      {phase !== "idle" && <Transcript lines={call.lines} partial={call.partial} />}

      {call.problem && (
        <p
          role="alert"
          className="flex w-full items-start gap-2 rounded-lg bg-destructive/10 px-4 py-3 text-left text-sm text-destructive"
        >
          <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
          {call.problem}
        </p>
      )}

      {active ? (
        <div className="grid w-full grid-cols-2 gap-3">
          <Button
            variant="outline"
            aria-pressed={muted}
            onClick={call.toggleMute}
            className="h-12 text-base"
          >
            {muted ? <Mic aria-hidden /> : <MicOff aria-hidden />}
            {muted ? "Unmute" : "Mute"}
          </Button>
          <Button
            onClick={call.end}
            className="h-12 bg-destructive text-base hover:bg-destructive/90"
          >
            <PhoneOff aria-hidden />
            End call
          </Button>
        </div>
      ) : (
        <Button
          onClick={call.start}
          className="h-14 w-full max-w-sm rounded-full text-base font-semibold sm:text-lg"
        >
          <Phone aria-hidden className="size-5" />
          {phase === "ended" ? "Talk again" : "Talk to receptionist"}
        </Button>
      )}

      <details className="w-full text-left text-sm">
        <summary className="mx-auto w-fit cursor-pointer rounded text-muted-foreground underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50">
          Microphone not working?
        </summary>
        <ul className="mt-3 flex list-disc flex-col gap-1.5 pl-5 text-muted-foreground">
          <li>When your browser asks, choose Allow.</li>
          <li>
            If it is blocked, click the icon next to the web address, allow the
            microphone, and try again.
          </li>
          <li>
            On a Mac, also check System Settings, Privacy &amp; Security, Microphone.
          </li>
          <li>Close other apps that are using the microphone.</li>
        </ul>
      </details>
    </section>
  );
}
