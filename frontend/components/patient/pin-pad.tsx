"use client";

import { Delete } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Button } from "@/components/ui/button";
import type { PinState } from "@/lib/voice-call";

const LENGTH = 4;
const KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];

/**
 * A private way to give the PIN, and the only place that shows what we heard. Typed digits stay
 * hidden, because the patient knows what they typed.
 */
export function PinPad({
  heard,
  onSend,
  onTyping,
}: {
  heard: PinState;
  onSend: (pin: string) => void;
  onTyping: () => void;
}) {
  const [typed, setTyped] = useState("");

  function change(next: string) {
    const digits = next.replace(/[^0-9]/g, "").slice(0, LENGTH);
    if (digits === typed) return;
    setTyped(digits);
    onTyping();
  }

  function send(event: FormEvent) {
    event.preventDefault();
    if (typed.length !== LENGTH) return;
    onSend(typed);
    setTyped("");
  }

  const digits = typed ? "•".repeat(typed.length) : heard.digits;
  return (
    <form onSubmit={send} aria-label="Your PIN" className="flex w-full max-w-64 flex-col gap-3">
      <div aria-hidden className="flex justify-center gap-2.5">
        {Array.from({ length: LENGTH }, (_, index) => (
          <span
            key={index}
            className={`flex size-11 items-center justify-center rounded-xl border-2 text-xl font-semibold tabular-nums ${
              digits[index] ? "border-primary bg-accent" : "border-input"
            }`}
          >
            {digits[index]}
          </span>
        ))}
      </div>
      <p role="status" className="min-h-10 text-sm text-balance text-muted-foreground">
        {!typed && heard.digits && (
          <span className="sr-only">We heard {heard.digits.split("").join(" ")}. </span>
        )}
        {typed
          ? "Typed digits stay hidden."
          : heard.check
            ? "Is this the PIN you said? Say “haan” or “nahi”, or type it."
            : "Say your 4-digit PIN, or type it here to keep it private."}
      </p>
      {/* For a keyboard, and for screen readers. The buttons below fill in the same field. */}
      <input
        type="password"
        inputMode="none"
        autoComplete="off"
        aria-label="Type your 4-digit PIN"
        value={typed}
        onChange={(event) => change(event.target.value)}
        className="h-9 rounded-lg border border-input bg-transparent px-3 text-center tracking-[0.5em] outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
      />
      <div className="grid grid-cols-3 gap-2">
        {KEYS.map((key) => (
          <Key key={key} onClick={() => change(typed + key)}>
            {key}
          </Key>
        ))}
        <Key label="Delete the last digit" onClick={() => change(typed.slice(0, -1))}>
          <Delete aria-hidden />
        </Key>
        <Key onClick={() => change(`${typed}0`)}>0</Key>
        <Button
          type="submit"
          aria-label="Use this PIN"
          disabled={typed.length !== LENGTH}
          className="h-11 text-base"
        >
          OK
        </Button>
      </div>
    </form>
  );
}

function Key({
  label,
  onClick,
  children,
}: {
  label?: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      type="button"
      variant="outline"
      aria-label={label}
      onClick={onClick}
      className="h-11 text-lg"
    >
      {children}
    </Button>
  );
}
