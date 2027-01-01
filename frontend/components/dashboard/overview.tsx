"use client";

import { Bot, CalendarCheck, CalendarX, Clock } from "lucide-react";
import { SOURCES } from "@/components/dashboard/badges";
import { CountChart } from "@/components/dashboard/count-chart";
import { LiveStatus } from "@/components/dashboard/live-status";
import { StatCard } from "@/components/dashboard/stat-card";
import { UpcomingList } from "@/components/dashboard/upcoming-list";
import { useLiveData } from "@/hooks/use-live-data";
import { formatDate, formatShortDate } from "@/lib/format";
import type { Summary } from "@/lib/types";

const REQUEST = { path: "/dashboard/summary" };

export function Overview({ initial }: { initial: Summary }) {
  const live = useLiveData<Summary>(REQUEST, initial);
  const summary = live.data ?? initial;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="font-medium">Today at the clinic</h2>
        <LiveStatus {...live} onRefresh={() => void live.refresh()} />
      </div>
      <div className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
        <StatCard
          icon={CalendarCheck}
          label="Booked"
          value={summary.booked_today}
          note="Appointments for today"
        />
        <StatCard
          icon={CalendarX}
          label="Cancelled"
          value={summary.cancelled_today}
          note="Were planned for today"
        />
        <StatCard
          icon={Clock}
          label="Free slots"
          value={summary.free_slots_today}
          note="Still open today"
        />
        <StatCard
          icon={Bot}
          label="Booked by AI"
          value={summary.ai_bookings_today}
          note="Made today by voice or chat"
        />
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <CountChart
          title="Bookings made each day"
          description="Last 7 days, including ones cancelled later"
          rows={summary.bookings_by_day.map(({ day, count }) => ({
            label: formatShortDate(day),
            longLabel: formatDate(day),
            count,
          }))}
        />
        <CountChart
          horizontal
          title="Where bookings came from"
          description="Last 7 days. Older bookings have an unknown source"
          rows={summary.bookings_by_source.map(({ source, count }) => ({
            label: SOURCES[source].label,
            count,
          }))}
        />
      </div>
      <UpcomingList appointments={summary.upcoming} />
    </div>
  );
}
