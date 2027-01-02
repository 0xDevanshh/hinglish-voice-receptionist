import { LoaderCircle, Mic, MicOff, PhoneOff } from "lucide-react";
import type { CallState } from "@/lib/voice-call";

const BAR_DELAYS = ["0ms", "180ms", "360ms", "120ms", "260ms"];

/** A calm picture of what is happening. The same is always written next to it in words. */
export function VoiceOrb({
  state,
  muted = false,
}: {
  state: CallState | "idle" | "ended";
  muted?: boolean;
}) {
  const live = state === "listening" || state === "speaking";
  return (
    <div aria-hidden className="relative flex size-36 items-center justify-center sm:size-40">
      <span
        className={`absolute inset-0 rounded-full bg-primary/10 ${live ? "motion-safe:animate-call-ring" : ""}`}
      />
      <span
        className={`absolute inset-4 rounded-full bg-primary/15 ${live ? "motion-safe:animate-call-ring [animation-delay:300ms]" : ""}`}
      />
      <span
        className={`relative flex size-20 items-center justify-center rounded-full text-primary-foreground sm:size-24 ${
          state === "ended" ? "bg-muted-foreground" : "bg-primary"
        }`}
      >
        <Picture state={state} muted={muted} />
      </span>
    </div>
  );
}

function Picture({
  state,
  muted,
}: {
  state: CallState | "idle" | "ended";
  muted: boolean;
}) {
  if (state === "ended") return <PhoneOff className="size-8" />;
  if (state === "connecting" || state === "thinking") {
    return <LoaderCircle className="size-9 motion-safe:animate-spin motion-safe:[animation-duration:2s]" />;
  }
  if (state === "speaking") {
    return (
      <span className="flex h-10 items-center gap-1">
        {BAR_DELAYS.map((delay) => (
          <span
            key={delay}
            style={{ animationDelay: delay }}
            className="h-full w-1.5 rounded-full bg-current motion-safe:animate-call-bar motion-reduce:h-6"
          />
        ))}
      </span>
    );
  }
  return muted ? <MicOff className="size-9" /> : <Mic className="size-9" />;
}
