"use client";

import { CalendarPlus } from "lucide-react";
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
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";
import { useLiveData } from "@/hooks/use-live-data";
import { useSave } from "@/hooks/use-save";
import { clinicDate, formatDateTime } from "@/lib/format";
import type { Doctor } from "@/lib/types";

const DOCTORS = { path: "/doctors" };

export function NewAppointment() {
  const [open, setOpen] = useState(false);
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button className="h-9">
          <CalendarPlus aria-hidden />
          <span className="sr-only sm:not-sr-only">New appointment</span>
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        <DialogHeader>
          <DialogTitle>New appointment</DialogTitle>
          <DialogDescription>For a patient at the desk.</DialogDescription>
        </DialogHeader>
        <BookingForm onDone={() => setOpen(false)} />
      </DialogContent>
    </Dialog>
  );
}

function BookingForm({ onDone }: { onDone: () => void }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  const [doctorId, setDoctorId] = useState<number | null>(null);
  const [date, setDate] = useState(() => clinicDate(new Date()));
  const [slot, setSlot] = useState<string | null>(null);
  const doctors = useLiveData<Doctor[]>(DOCTORS);
  const { busy, error, save } = useSave(onDone, () => setSlot(null));

  function book(event: FormEvent) {
    event.preventDefault();
    if (!slot || busy) return;
    void save(
      {
        path: "/appointments",
        body: {
          doctor_id: doctorId,
          patient_name: name,
          patient_phone: phone,
          start_time: slot,
        },
      },
      `Booked for ${formatDateTime(slot)}`,
    );
  }

  return (
    <form onSubmit={book} className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <Label htmlFor="patient-name">Patient name</Label>
        <Input
          id="patient-name"
          required
          maxLength={100}
          autoComplete="off"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="patient-phone">Mobile number</Label>
        <Input
          id="patient-phone"
          type="tel"
          inputMode="tel"
          required
          maxLength={20}
          autoComplete="off"
          aria-describedby="patient-phone-help"
          value={phone}
          onChange={(event) => setPhone(event.target.value)}
        />
        <p id="patient-phone-help" className="text-xs text-muted-foreground">
          10 digits, for example 90000 00001
        </p>
      </div>
      <div className="flex flex-col gap-2">
        <Label htmlFor="doctor">Doctor</Label>
        <NativeSelect
          id="doctor"
          required
          className="w-full"
          value={doctorId ?? ""}
          onChange={(event) => {
            setDoctorId(Number(event.target.value) || null);
            setSlot(null);
          }}
        >
          <NativeSelectOption value="">
            {doctors.isLoading ? "Loading doctors…" : "Choose a doctor"}
          </NativeSelectOption>
          {doctors.data?.map((doctor) => (
            <NativeSelectOption key={doctor.id} value={doctor.id}>
              {doctor.name}, {doctor.speciality}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <SlotPicker
        doctorId={doctorId}
        date={date}
        slot={slot}
        onDateChange={(value) => {
          setDate(value);
          setSlot(null);
        }}
        onSlotChange={setSlot}
      />
      <FormError message={error ?? doctors.error} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          Close
        </Button>
        <Button type="submit" disabled={busy || !slot}>
          {busy ? "Booking…" : "Book appointment"}
        </Button>
      </DialogFooter>
    </form>
  );
}
