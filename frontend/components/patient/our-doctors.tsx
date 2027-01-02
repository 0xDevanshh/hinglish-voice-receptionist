import { DoctorBrowser } from "@/components/patient/doctor-browser";
import { Skeleton } from "@/components/ui/skeleton";
import { getPublicHospitals } from "@/lib/server/backend";

export async function OurDoctors() {
  const hospitals = await getPublicHospitals();
  if (!hospitals?.length) {
    return (
      <p className="mt-5 rounded-2xl border bg-card p-5 text-sm text-muted-foreground">
        {hospitals
          ? "No doctors are taking appointments right now."
          : "We could not load the doctors right now. Please refresh the page in a moment."}
      </p>
    );
  }
  return <DoctorBrowser hospitals={hospitals} />;
}

export function DoctorsLoading() {
  return (
    <div className="mt-5 flex flex-col gap-4" aria-hidden>
      <Skeleton className="h-24 rounded-2xl" />
      <div className="grid gap-4 sm:grid-cols-2">
        <Skeleton className="h-36 rounded-2xl" />
        <Skeleton className="h-36 rounded-2xl" />
      </div>
    </div>
  );
}
