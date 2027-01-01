"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { API_URL } from "@/lib/api";

const MAX_LENGTH = 500;
const TIMEOUT_MS = 120_000;
const GREETING =
  "Namaste! Main clinic ki AI receptionist hoon. Main appointment book karne, badalne ya cancel karne mein madad kar sakti hoon. Aap Hinglish, Hindi ya English mein likh sakte hain.";
const CONNECTION_ERROR =
  "We could not reach the receptionist, so your last message may or may not have been handled. Please ask about your appointment before trying to book again.";

type Message = { id: number; from: "patient" | "receptionist"; text: string };

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [draft, setDraft] = useState("");
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sessionId = useRef<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const nextId = useRef(1);
  const input = useRef<HTMLInputElement>(null);
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [messages, waiting]);

  useEffect(() => () => request.current?.abort(), []);

  function addMessage(from: Message["from"], text: string) {
    const id = nextId.current++;
    setMessages((current) => [...current, { id, from, text }]);
  }

  async function send(event: FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || waiting) return;

    const controller = new AbortController();
    request.current = controller;
    addMessage("patient", text);
    setDraft("");
    setError(null);
    setWaiting(true);

    try {
      const response = await fetch(`${API_URL}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message: text, session_id: sessionId.current }),
        signal: AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(TIMEOUT_MS),
        ]),
      });
      const body: { session_id?: string; reply?: string; message?: string } =
        await response.json();
      if (controller.signal.aborted) return;
      if (body.session_id) sessionId.current = body.session_id;
      if (response.ok && body.reply) {
        addMessage("receptionist", body.reply);
      } else {
        setError(body.message ?? CONNECTION_ERROR);
      }
    } catch {
      if (!controller.signal.aborted) setError(CONNECTION_ERROR);
    } finally {
      if (!controller.signal.aborted) {
        setWaiting(false);
        input.current?.focus();
      }
    }
  }

  function startNewChat() {
    request.current?.abort();
    sessionId.current = null;
    setMessages([]);
    setDraft("");
    setError(null);
    setWaiting(false);
    input.current?.focus();
  }

  return (
    <section
      aria-label="Chat with the receptionist"
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div
        ref={log}
        role="log"
        aria-label="Messages"
        tabIndex={0}
        className="flex min-h-64 flex-1 flex-col gap-3 overflow-y-auto rounded-xl border border-zinc-300 p-4 dark:border-zinc-700"
      >
        <Bubble from="receptionist" text={GREETING} />
        {messages.map((message) => (
          <Bubble key={message.id} from={message.from} text={message.text} />
        ))}
        {waiting && (
          <p className="text-sm text-zinc-600 motion-safe:animate-pulse dark:text-zinc-400">
            Receptionist is typing…
          </p>
        )}
      </div>

      {error && (
        <p
          role="alert"
          className="rounded-lg bg-red-100 px-4 py-2 text-red-900 dark:bg-red-950 dark:text-red-100"
        >
          {error}
        </p>
      )}

      <form onSubmit={send} className="flex gap-2">
        <label htmlFor="message" className="sr-only">
          Your message
        </label>
        <input
          ref={input}
          id="message"
          value={draft}
          onChange={(event) => setDraft(event.target.value)}
          maxLength={MAX_LENGTH}
          autoComplete="off"
          placeholder="Type your message"
          className="min-w-0 flex-1 rounded-lg border border-zinc-400 px-4 py-3 dark:border-zinc-600"
        />
        <button
          type="submit"
          disabled={waiting || !draft.trim()}
          className="rounded-lg bg-teal-800 px-5 py-3 font-medium text-white disabled:opacity-50"
        >
          Send
        </button>
      </form>
      <button
        type="button"
        onClick={startNewChat}
        className="self-start py-2 text-sm underline underline-offset-4"
      >
        New chat
      </button>
    </section>
  );
}

function Bubble({ from, text }: Omit<Message, "id">) {
  const isPatient = from === "patient";
  return (
    <p
      className={`max-w-[85%] rounded-2xl px-4 py-2 break-words whitespace-pre-wrap ${
        isPatient
          ? "self-end bg-teal-800 text-white"
          : "self-start bg-zinc-100 dark:bg-zinc-800"
      }`}
    >
      <span className="sr-only">{isPatient ? "You: " : "Receptionist: "}</span>
      {text}
    </p>
  );
}
