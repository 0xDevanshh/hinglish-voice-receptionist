"use client";

import { CalendarCheck, CalendarClock, CalendarX, History, KeyRound } from "lucide-react";
import { useState } from "react";
import { EmptyState } from "@/components/dashboard/empty-state";
import { LiveStatus } from "@/components/dashboard/live-status";
import { Pagination } from "@/components/dashboard/pagination";
import { Card, CardContent } from "@/components/ui/card";
import { useLiveData } from "@/hooks/use-live-data";
import { formatDateTime } from "@/lib/format";
import type { ActivityEvent, Page } from "@/lib/types";

const ICONS = {
  booked: CalendarCheck,
  rescheduled: CalendarClock,
  cancelled: CalendarX,
  pin_reset: KeyRound,
};

export function Activity({ initial }: { initial: Page<ActivityEvent> }) {
  const [page, setPage] = useState(1);
  const live = useLiveData<Page<ActivityEvent>>(
    { path: `/dashboard/activity?page=${page}` },
    initial,
  );
  const events = live.data ?? initial;

  return (
    <Card>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-medium">Changes to appointments</h2>
          <LiveStatus {...live} onRefresh={() => void live.refresh()} />
        </div>
        {events.items.length === 0 ? (
          <EmptyState
            icon={History}
            title="No changes yet"
            text="Every new booking, move and cancellation will be listed here. Changes made before this page existed were not recorded."
          />
        ) : (
          <ol
            aria-busy={live.isLoading}
            className={`divide-y ${live.isLoading ? "opacity-50" : ""}`}
          >
            {events.items.map((event) => (
              <EventRow key={event.id} event={event} />
            ))}
          </ol>
        )}
        <Pagination
          page={page}
          pageSize={events.page_size}
          total={events.total}
          noun="change"
          onChange={setPage}
        />
      </CardContent>
    </Card>
  );
}

function EventRow({ event }: { event: ActivityEvent }) {
  const Icon = ICONS[event.action];
  return (
    <li className="flex gap-3 py-3">
      <span className="mt-0.5 flex size-8 shrink-0 items-center justify-center rounded-full bg-accent text-primary">
        <Icon aria-hidden className="size-4" />
      </span>
      <div className="min-w-0 flex-1 text-sm">
        <p className="break-words">
          <span className="font-medium">{who(event)}</span>{" "}
          {event.action === "pin_reset" ? "reset the PIN of" : event.action}{" "}
          <span className="font-medium">{event.patient_name}</span>
          {event.action !== "pin_reset" && ` with ${event.doctor_name}`}
        </p>
        <p className="text-muted-foreground">{whatChanged(event)}</p>
        <p className="text-xs text-muted-foreground">
          Changed <time dateTime={event.created_at}>{formatDateTime(event.created_at)}</time>
        </p>
      </div>
    </li>
  );
}

function who({ actor, staff_email }: ActivityEvent) {
  if (actor === "voice") return "Voice agent";
  if (actor === "chat") return "Chat agent";
  if (actor === "staff") return staff_email ?? "Staff";
  return "Unknown";
}

function whatChanged({ action, old_start_time, new_start_time }: ActivityEvent) {
  if (action === "pin_reset") return "The patient was logged out everywhere";
  const before = old_start_time && formatDateTime(old_start_time);
  const after = new_start_time && formatDateTime(new_start_time);
  if (action === "rescheduled") return `From ${before} to ${after}`;
  return action === "booked" ? `For ${after}` : `Was ${before}`;
}
