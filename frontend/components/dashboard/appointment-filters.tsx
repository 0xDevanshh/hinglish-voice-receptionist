"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import type { Filters } from "@/lib/filters";
import { addDays, isDate } from "@/lib/format";
import type { Doctor, Status } from "@/lib/types";

export function AppointmentFilters({
  filters,
  doctors,
  today,
  showDays,
  onChange,
}: {
  filters: Filters;
  doctors: Doctor[];
  today: string;
  showDays: boolean;
  onChange: (change: Partial<Filters>) => void;
}) {
  return (
    <div className="flex flex-wrap items-end gap-3">
      {showDays && (
        <div className="flex flex-col gap-2">
          <Label htmlFor="day">Day</Label>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon"
              onClick={() => onChange({ day: addDays(filters.day, -1) })}
            >
              <ChevronLeft aria-hidden />
              <span className="sr-only">Previous day</span>
            </Button>
            <Input
              id="day"
              type="date"
              required
              className="w-36"
              value={filters.day}
              onChange={(event) =>
                isDate(event.target.value) && onChange({ day: event.target.value })
              }
            />
            <Button
              variant="outline"
              size="icon"
              onClick={() => onChange({ day: addDays(filters.day, 1) })}
            >
              <ChevronRight aria-hidden />
              <span className="sr-only">Next day</span>
            </Button>
            <Button
              variant="outline"
              disabled={filters.day === today}
              onClick={() => onChange({ day: today })}
            >
              Today
            </Button>
          </div>
        </div>
      )}
      <div className="flex flex-col gap-2">
        <Label htmlFor="doctor-filter">Doctor</Label>
        <NativeSelect
          id="doctor-filter"
          value={filters.doctorId ?? ""}
          onChange={(event) =>
            onChange({ doctorId: Number(event.target.value) || null })
          }
        >
          <NativeSelectOption value="">All doctors</NativeSelectOption>
          {doctors.map((doctor) => (
            <NativeSelectOption key={doctor.id} value={doctor.id}>
              {doctor.name}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="status-filter">Status</Label>
        <NativeSelect
          id="status-filter"
          value={filters.status ?? ""}
          onChange={(event) =>
            onChange({ status: (event.target.value || null) as Status | null })
          }
        >
          <NativeSelectOption value="">All</NativeSelectOption>
          <NativeSelectOption value="booked">Booked</NativeSelectOption>
          <NativeSelectOption value="cancelled">Cancelled</NativeSelectOption>
        </NativeSelect>
      </div>
    </div>
  );
}
