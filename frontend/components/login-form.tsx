"use client";

import { type FormEvent, useRef, useState } from "react";
import { FormError } from "@/components/dashboard/form-error";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { callApi, errorMessage, openFresh } from "@/lib/client-api";

export function LoginForm() {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const password = useRef<HTMLInputElement>(null);

  async function logIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await callApi({
        path: "/auth/login",
        body: { email: form.get("email"), password: form.get("password") },
      });
      openFresh("/dashboard");
    } catch (problem) {
      setError(errorMessage(problem));
      setBusy(false);
      if (password.current) {
        password.current.value = "";
        password.current.focus();
      }
    }
  }

  return (
    <Card>
      <CardContent>
        {/* POST, so that without JavaScript the password could never end up in the URL. */}
        <form method="post" onSubmit={logIn} className="flex flex-col gap-4">
          <div className="flex flex-col gap-2">
            <Label htmlFor="email">Email</Label>
            <Input
              id="email"
              name="email"
              type="email"
              autoComplete="username"
              required
              maxLength={254}
              className="h-10"
            />
          </div>
          <div className="flex flex-col gap-2">
            <Label htmlFor="password">Password</Label>
            <Input
              ref={password}
              id="password"
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={200}
              className="h-10"
            />
          </div>
          <FormError message={error} />
          <Button type="submit" disabled={busy} className="h-10">
            {busy ? "Logging in…" : "Log in"}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}
