"use client";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { useLiveData } from "@/hooks/use-live-data";
import { clinicDate, formatTime } from "@/lib/format";
import type { FreeSlots } from "@/lib/types";

/** A date and its free slots. The list stays fresh while the form is open. */
export function SlotPicker({
  doctorId,
  date,
  slot,
  onDateChange,
  onSlotChange,
}: {
  doctorId: number | null;
  date: string;
  slot: string | null;
  onDateChange: (date: string) => void;
  onSlotChange: (slot: string) => void;
}) {
  const live = useLiveData<FreeSlots>(
    doctorId && date
      ? { path: `/doctors/${doctorId}/slots?date=${date}` }
      : null,
  );
  const slots = live.data?.slots;

  return (
    <>
      <div className="flex flex-col gap-2">
        <Label htmlFor="slot-date">Date</Label>
        <Input
          id="slot-date"
          type="date"
          required
          min={clinicDate(new Date())}
          value={date}
          onChange={(event) => onDateChange(event.target.value)}
        />
      </div>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-sm font-medium">Free slots</legend>
        {!doctorId || !date ? (
          <p className="text-sm text-muted-foreground">
            Choose a doctor and a date first.
          </p>
        ) : live.error ? (
          <p role="status" className="text-sm text-destructive">
            {live.error}
          </p>
        ) : live.isLoading || !slots ? (
          <Skeleton className="h-20 w-full" />
        ) : slots.length === 0 ? (
          <p role="status" className="text-sm text-muted-foreground">
            No free slots on this date. Please choose another date.
          </p>
        ) : (
          <div className="grid max-h-44 grid-cols-3 gap-2 overflow-y-auto p-1 sm:grid-cols-4">
            {slots.map((value) => (
              <label
                key={value}
                className="flex h-9 cursor-pointer items-center justify-center rounded-lg border border-input text-sm has-checked:border-primary has-checked:bg-primary has-checked:font-medium has-checked:text-primary-foreground has-focus-visible:ring-3 has-focus-visible:ring-ring/50"
              >
                <input
                  type="radio"
                  name="slot"
                  value={value}
                  checked={slot === value}
                  onChange={() => onSlotChange(value)}
                  className="sr-only"
                />
                {formatTime(value)}
              </label>
            ))}
          </div>
        )}
        {slot && slots && !live.isLoading && !slots.includes(slot) && (
          <p role="status" className="text-sm text-destructive">
            {formatTime(slot)} is no longer free. Please choose another slot.
          </p>
        )}
      </fieldset>
    </>
  );
}
