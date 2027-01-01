"use client";

import { useState } from "react";
import { Chat } from "@/components/chat";
import { VoiceCall } from "@/components/voice-call";

/** Text chat, with a voice call that can open over it. */
export function ReceptionDesk() {
  const [calling, setCalling] = useState(false);

  return (
    <>
      {calling ? (
        <VoiceCall onClose={() => setCalling(false)} />
      ) : (
        <div className="flex flex-col gap-1">
          <button
            type="button"
            onClick={() => setCalling(true)}
            className="rounded-lg bg-teal-800 px-5 py-3 font-medium text-white"
          >
            Talk to receptionist
          </button>
          <p className="text-sm text-zinc-600 dark:text-zinc-400">
            Your voice is sent to Sarvam AI for processing. We do not record it.
          </p>
        </div>
      )}
      {/* Hidden instead of removed, so the chat is still there after the call. */}
      <div className={calling ? "hidden" : "flex min-h-0 flex-1 flex-col"}>
        <Chat />
      </div>
    </>
  );
}
