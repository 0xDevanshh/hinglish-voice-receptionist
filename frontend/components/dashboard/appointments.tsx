"use client";

import { CalendarSearch } from "lucide-react";
import { useState } from "react";
import { AppointmentFilters } from "@/components/dashboard/appointment-filters";
import { AppointmentList, type Change } from "@/components/dashboard/appointment-list";
import { CancelDialog } from "@/components/dashboard/cancel-dialog";
import { EmptyState } from "@/components/dashboard/empty-state";
import { FormError } from "@/components/dashboard/form-error";
import { LiveStatus } from "@/components/dashboard/live-status";
import { Pagination } from "@/components/dashboard/pagination";
import { PhoneSearch } from "@/components/dashboard/phone-search";
import { RescheduleDialog } from "@/components/dashboard/reschedule-dialog";
import { ResetPinDialog } from "@/components/dashboard/reset-pin-dialog";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { useLiveData } from "@/hooks/use-live-data";
import { type Filters, toQuery } from "@/lib/filters";
import { formatDate } from "@/lib/format";
import type { Appointment, Doctor, Page } from "@/lib/types";

export function Appointments({
  initial,
  initialFilters,
  doctors,
  today,
  canManage,
}: {
  initial: Page<Appointment>;
  initialFilters: Filters;
  doctors: Doctor[];
  today: string;
  canManage: boolean;
}) {
  const [filters, setFilters] = useState(initialFilters);
  const [phone, setPhone] = useState<string | null>(null);
  const [change, setChange] = useState<Change | null>(null);

  const live = useLiveData<Page<Appointment>>(
    phone
      ? {
          path: "/appointments/search",
          body: {
            patient_phone: phone,
            doctor_id: filters.doctorId,
            status: filters.status,
            page: filters.page,
          },
        }
      : { path: `/appointments?${toQuery(filters)}` },
    initial,
  );

  function update(changes: Partial<Filters>) {
    const next = { ...filters, page: 1, ...changes };
    setFilters(next);
    // Keep the filters after a reload. The phone number is left out on purpose.
    window.history.replaceState(null, "", `?${toQuery(next)}`);
  }

  function search(number: string | null) {
    setPhone(number);
    update({});
  }

  const page = live.data;
  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardContent className="flex flex-wrap items-end gap-x-6 gap-y-3">
          <AppointmentFilters
            filters={filters}
            doctors={doctors}
            today={today}
            showDays={!phone}
            onChange={update}
          />
          {canManage && <PhoneSearch active={phone !== null} onSearch={search} />}
        </CardContent>
      </Card>

      <Card>
        <CardContent className="flex flex-col gap-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-medium">
              {phone ? "All appointments for this number" : formatDate(filters.day)}
            </h2>
            <LiveStatus
              updatedAt={live.updatedAt}
              error={page && live.error}
              onRefresh={() => void live.refresh()}
            />
          </div>
          {!page ? (
            live.error ? (
              <FormError message={live.error} />
            ) : (
              <Skeleton className="h-64 w-full" />
            )
          ) : (
            <div
              aria-busy={live.isLoading}
              className={`flex flex-col gap-4 ${live.isLoading ? "opacity-50" : ""}`}
            >
              {page.items.length === 0 ? (
                <EmptyState
                  icon={CalendarSearch}
                  title="No appointments found"
                  text={
                    phone
                      ? "Check the number, or clear the doctor and status filters."
                      : "Nothing matches this day and these filters. Try another day."
                  }
                />
              ) : (
                <AppointmentList
                  appointments={page.items}
                  canManage={canManage}
                  onChange={setChange}
                />
              )}
              <Pagination
                page={filters.page}
                pageSize={page.page_size}
                total={page.total}
                noun="appointment"
                onChange={(number) => update({ page: number })}
              />
            </div>
          )}
        </CardContent>
      </Card>

      {change?.kind === "reschedule" && (
        <RescheduleDialog
          appointment={change.appointment}
          onClose={() => setChange(null)}
        />
      )}
      {change?.kind === "reset-pin" && (
        <ResetPinDialog
          appointment={change.appointment}
          onClose={() => setChange(null)}
        />
      )}
      {change?.kind === "cancel" && (
        <CancelDialog
          appointment={change.appointment}
          onClose={() => setChange(null)}
        />
      )}
    </div>
  );
}
