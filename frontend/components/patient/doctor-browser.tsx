"use client";

import { Stethoscope } from "lucide-react";
import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { describeSchedule } from "@/lib/schedule";
import type { PublicDoctor, PublicHospital } from "@/lib/types";

/** Choose a hospital and a department to see its doctors. */
export function DoctorBrowser({ hospitals }: { hospitals: PublicHospital[] }) {
  const [hospitalId, setHospitalId] = useState(hospitals[0].id);
  // By name, so that the same department stays open when the hospital changes.
  const [departmentName, setDepartmentName] = useState("");
  const hospital = hospitals.find(({ id }) => id === hospitalId) ?? hospitals[0];
  const department =
    hospital.departments.find(({ name }) => name === departmentName) ?? hospital.departments[0];

  return (
    <div className="mt-5 flex flex-col gap-5">
      <Choices
        label="Hospital"
        names={hospitals.map(({ name }) => name)}
        chosen={hospital.name}
        onChoose={(name) =>
          setHospitalId(hospitals.find((item) => item.name === name)?.id ?? hospitalId)
        }
      />
      <Choices
        label="Department"
        names={hospital.departments.map(({ name }) => name)}
        chosen={department?.name}
        onChoose={setDepartmentName}
      />
      <p role="status" className="sr-only">
        Showing {department?.name} at {hospital.name}
      </p>
      {department?.doctors.length ? (
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {department.doctors.map((doctor) => (
            <DoctorCard key={doctor.name} doctor={doctor} />
          ))}
        </ul>
      ) : (
        <p className="rounded-2xl border bg-card p-5 text-sm text-muted-foreground">
          No doctors are taking appointments here right now.
        </p>
      )}
    </div>
  );
}

function Choices({
  label,
  names,
  chosen,
  onChoose,
}: {
  label: string;
  names: string[];
  chosen?: string;
  onChoose: (name: string) => void;
}) {
  const id = useId();
  return (
    <div>
      <h3 id={id} className="mb-2 text-sm font-medium text-muted-foreground">
        {label}
      </h3>
      <div role="group" aria-labelledby={id} className="flex flex-wrap gap-2">
        {names.map((name) => (
          <Button
            key={name}
            variant={name === chosen ? "default" : "outline"}
            size="lg"
            aria-pressed={name === chosen}
            onClick={() => onChoose(name)}
          >
            {name}
          </Button>
        ))}
      </div>
    </div>
  );
}

function DoctorCard({ doctor }: { doctor: PublicDoctor }) {
  return (
    <li className="flex flex-col gap-4 rounded-2xl border bg-card p-5">
      <div className="flex items-center gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-accent text-accent-foreground">
          <Stethoscope aria-hidden className="size-5" />
        </span>
        <div className="min-w-0">
          <h4 className="font-medium">{doctor.name}</h4>
          <p className="text-sm text-muted-foreground">{doctor.speciality}</p>
        </div>
      </div>
      <dl className="flex flex-col gap-2 text-sm">
        {describeSchedule(doctor.schedule).map(({ days, hours }) => (
          <div key={days}>
            <dt className="font-medium">{days}</dt>
            <dd className="text-muted-foreground">{hours}</dd>
          </div>
        ))}
      </dl>
    </li>
  );
}
