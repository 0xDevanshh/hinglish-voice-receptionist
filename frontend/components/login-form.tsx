"use client";

import { type FormEvent, type ReactNode, useRef, useState } from "react";
import { FormError } from "@/components/dashboard/form-error";
import { Button } from "@/components/ui/button";
import { callApi, errorMessage, openFresh } from "@/lib/client-api";

/** Sends the fields inside it to log in. After a mistake, only the secret field is emptied. */
export function LoginForm({
  path,
  next,
  children,
}: {
  path: string;
  next: string;
  children: ReactNode;
}) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const form = useRef<HTMLFormElement>(null);

  async function send(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError(null);
    try {
      await callApi({ path, body });
      openFresh(next);
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
      const secret = form.current?.querySelector<HTMLInputElement>("[type=password]");
      if (secret) {
        secret.value = "";
        secret.focus();
      }
    }
  }

  return (
    // POST, so that without JavaScript a secret could never end up in the URL.
    <form ref={form} method="post" onSubmit={send} className="flex flex-col gap-4">
      {children}
      <FormError message={error} />
      <Button type="submit" disabled={busy} className="h-10">
        {busy ? "Please wait…" : "Log in"}
      </Button>
    </form>
  );
}
