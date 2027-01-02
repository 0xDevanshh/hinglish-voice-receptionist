import { SourceLabel, StatusBadge } from "@/components/dashboard/badges";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatDateTime, formatDay, formatPhone, formatTime } from "@/lib/format";
import type { Appointment } from "@/lib/types";

export type Change = { kind: "reschedule" | "cancel" | "reset-pin"; appointment: Appointment };

type Props = {
  appointments: Appointment[];
  canManage: boolean;
  onChange: (change: Change) => void;
};

/** A table on wide screens and cards on small ones. */
export function AppointmentList(props: Props) {
  return (
    <>
      <div className="hidden lg:block">
        <AppointmentTable {...props} />
      </div>
      <div className="lg:hidden">
        <AppointmentCards {...props} />
      </div>
    </>
  );
}

function AppointmentTable({ appointments, canManage, onChange }: Props) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Date and time</TableHead>
          <TableHead>Patient</TableHead>
          <TableHead>Phone</TableHead>
          <TableHead>Doctor</TableHead>
          <TableHead>Source</TableHead>
          <TableHead>Status</TableHead>
          {canManage && <TableHead className="text-right">Actions</TableHead>}
        </TableRow>
      </TableHeader>
      <TableBody>
        {appointments.map((appointment) => (
          <TableRow key={appointment.id} className="h-14">
            <TableCell>
              <span className="block font-medium">
                {formatTime(appointment.start_time)}
              </span>
              <span className="text-xs text-muted-foreground">
                {formatDay(appointment.start_time)}
              </span>
            </TableCell>
            <TableCell className="max-w-48 truncate font-medium">
              {appointment.patient_name}
            </TableCell>
            <TableCell className="tabular-nums">
              {formatPhone(appointment.patient_phone)}
            </TableCell>
            <TableCell>{appointment.doctor.name}</TableCell>
            <TableCell>
              <SourceLabel source={appointment.source} />
            </TableCell>
            <TableCell>
              <StatusBadge status={appointment.status} />
            </TableCell>
            {canManage && (
              <TableCell className="text-right">
                <Actions appointment={appointment} onChange={onChange} />
              </TableCell>
            )}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}

function AppointmentCards({ appointments, canManage, onChange }: Props) {
  return (
    <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      {appointments.map((appointment) => (
        <li key={appointment.id} className="flex min-w-0 flex-col gap-3 rounded-xl border p-4">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="truncate font-medium">{appointment.patient_name}</p>
              <p className="text-sm text-muted-foreground tabular-nums">
                {formatPhone(appointment.patient_phone)}
              </p>
            </div>
            <StatusBadge status={appointment.status} />
          </div>
          <div className="text-sm">
            <p className="font-medium">{formatDateTime(appointment.start_time)}</p>
            <p>{appointment.doctor.name}</p>
            <SourceLabel source={appointment.source} />
          </div>
          {canManage && (appointment.can_change || appointment.can_reset_pin) && (
            <Actions appointment={appointment} onChange={onChange} />
          )}
        </li>
      ))}
    </ul>
  );
}

function Actions({
  appointment,
  onChange,
}: {
  appointment: Appointment;
  onChange: (change: Change) => void;
}) {
  if (!appointment.can_change && !appointment.can_reset_pin) {
    return (
      <span className="text-xs text-muted-foreground">
        {appointment.status === "booked" ? "Past" : "None"}
      </span>
    );
  }
  const details = (
    <span className="sr-only">
      {" "}
      {appointment.patient_name}, {formatDateTime(appointment.start_time)}
    </span>
  );
  return (
    <span className="inline-flex flex-wrap justify-end gap-2">
      {appointment.can_reset_pin && (
        <Button
          variant="ghost"
          onClick={() => onChange({ kind: "reset-pin", appointment })}
        >
          Reset PIN{details}
        </Button>
      )}
      {appointment.can_change && (
        <>
          <Button
            variant="outline"
            onClick={() => onChange({ kind: "reschedule", appointment })}
          >
            Reschedule{details}
          </Button>
          <Button
            variant="ghost"
            className="text-destructive hover:bg-destructive/10 hover:text-destructive"
            onClick={() => onChange({ kind: "cancel", appointment })}
          >
            Cancel{details}
          </Button>
        </>
      )}
    </span>
  );
}
