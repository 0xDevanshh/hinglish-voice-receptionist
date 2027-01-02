"use client";

import { useState } from "react";
import { FormError } from "@/components/dashboard/form-error";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { announceChange, callApi, errorMessage } from "@/lib/client-api";
import { formatPhone } from "@/lib/format";
import type { Appointment } from "@/lib/types";

/** The new PIN exists only in this dialog. After closing it, nobody can see it again. */
export function ResetPinDialog({
  appointment,
  onClose,
}: {
  appointment: Appointment;
  onClose: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pin, setPin] = useState<string | null>(null);
  const phone = formatPhone(appointment.patient_phone);

  async function reset() {
    setBusy(true);
    setError(null);
    try {
      const path = `/appointments/${appointment.id}/reset-pin`;
      setPin((await callApi<{ pin: string }>({ path, method: "POST" })).pin);
      announceChange();
    } catch (problem) {
      setError(errorMessage(problem));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AlertDialog open onOpenChange={(open) => !open && !busy && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {pin ? `New PIN for ${phone}` : `Reset the PIN for ${phone}?`}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {pin
              ? "Tell the patient now. This PIN is shown only once."
              : "First make sure that you are speaking to the patient. Their old PIN stops working, and they are logged out everywhere."}
          </AlertDialogDescription>
        </AlertDialogHeader>
        {pin && (
          <p
            role="status"
            aria-label={`New PIN: ${pin.split("").join(" ")}`}
            className="rounded-xl bg-accent py-4 text-center text-3xl font-semibold tracking-[0.3em] tabular-nums"
          >
            {pin}
          </p>
        )}
        <FormError message={error} />
        <AlertDialogFooter>
          <AlertDialogCancel disabled={busy}>{pin ? "Done" : "Keep the old PIN"}</AlertDialogCancel>
          {!pin && (
            <Button disabled={busy} onClick={() => void reset()}>
              {busy ? "Resetting…" : "Reset PIN"}
            </Button>
          )}
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
