"use client";

import { type FormEvent, useState } from "react";
import { FormError } from "@/components/dashboard/form-error";
import { SlotPicker } from "@/components/dashboard/slot-picker";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { useSave } from "@/hooks/use-save";
import { clinicDate, formatDateTime } from "@/lib/format";
import type { Appointment } from "@/lib/types";

export function RescheduleDialog({
  appointment,
  onClose,
}: {
  appointment: Appointment;
  onClose: () => void;
}) {
  const [date, setDate] = useState(() =>
    clinicDate(new Date(appointment.start_time)),
  );
  const [slot, setSlot] = useState<string | null>(null);
  const { busy, error, save } = useSave(onClose, () => setSlot(null));

  function move(event: FormEvent) {
    event.preventDefault();
    if (!slot || busy) return;
    void save(
      {
        path: `/appointments/${appointment.id}/reschedule`,
        body: { new_start_time: slot },
      },
      `Moved to ${formatDateTime(slot)}`,
    );
  }

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Reschedule appointment</DialogTitle>
          <DialogDescription>
            {appointment.patient_name} with {appointment.doctor.name}, now on{" "}
            {formatDateTime(appointment.start_time)}.
          </DialogDescription>
        </DialogHeader>
        <form onSubmit={move} className="flex flex-col gap-4">
          <SlotPicker
            doctorId={appointment.doctor.id}
            date={date}
            slot={slot}
            onDateChange={(value) => {
              setDate(value);
              setSlot(null);
            }}
            onSlotChange={setSlot}
          />
          <FormError message={error} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>
              Keep current time
            </Button>
            <Button type="submit" disabled={busy || !slot}>
              {busy ? "Moving…" : "Move appointment"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
