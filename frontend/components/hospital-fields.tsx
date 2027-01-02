"use client";

import { useState } from "react";
import { Label } from "@/components/ui/label";
import { NativeSelect, NativeSelectOption } from "@/components/ui/native-select";

type Named = { id: number; name: string };

/** The department list only ever shows departments of the chosen hospital. */
export function HospitalFields({
  hospitals,
}: {
  hospitals: (Named & { departments: Named[] })[];
}) {
  const [hospitalId, setHospitalId] = useState("");
  const [departmentId, setDepartmentId] = useState("");
  const departments =
    hospitals.find((hospital) => String(hospital.id) === hospitalId)?.departments ?? [];

  return (
    <>
      <Field
        id="hospital_id"
        label="Hospital"
        placeholder="Choose a hospital"
        options={hospitals}
        value={hospitalId}
        onChange={(id) => {
          setHospitalId(id);
          setDepartmentId("");
        }}
      />
      <Field
        id="department_id"
        label="Department"
        placeholder={hospitalId ? "Choose a department" : "Choose a hospital first"}
        options={departments}
        value={departmentId}
        onChange={setDepartmentId}
      />
    </>
  );
}

function Field({
  id,
  label,
  placeholder,
  options,
  value,
  onChange,
}: {
  id: string;
  label: string;
  placeholder: string;
  options: Named[];
  value: string;
  onChange: (id: string) => void;
}) {
  return (
    <div className="flex flex-col gap-2 *:data-[slot=native-select-wrapper]:w-full">
      <Label htmlFor={id}>{label}</Label>
      <NativeSelect
        id={id}
        name={id}
        required
        disabled={options.length === 0}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="h-10"
      >
        <NativeSelectOption value="" disabled>
          {placeholder}
        </NativeSelectOption>
        {options.map((option) => (
          <NativeSelectOption key={option.id} value={option.id}>
            {option.name}
          </NativeSelectOption>
        ))}
      </NativeSelect>
    </div>
  );
}
