"use client";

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
import { useSave } from "@/hooks/use-save";
import { formatDateTime } from "@/lib/format";
import type { Appointment } from "@/lib/types";

export function CancelDialog({
  appointment,
  onClose,
}: {
  appointment: Appointment;
  onClose: () => void;
}) {
  const { busy, error, save } = useSave(onClose);

  return (
    <AlertDialog open onOpenChange={(open) => !open && onClose()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Cancel this appointment?</AlertDialogTitle>
          <AlertDialogDescription>
            {appointment.patient_name} with {appointment.doctor.name} on{" "}
            {formatDateTime(appointment.start_time)}. The slot becomes free for
            others. The patient is not told automatically.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <FormError message={error} />
        <AlertDialogFooter>
          <AlertDialogCancel>Keep appointment</AlertDialogCancel>
          {/* A normal button, so the dialog stays open if this fails. */}
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() =>
              void save(
                {
                  path: `/appointments/${appointment.id}/cancel`,
                  method: "POST",
                },
                "Appointment cancelled",
              )
            }
          >
            {busy ? "Cancelling…" : "Cancel appointment"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
