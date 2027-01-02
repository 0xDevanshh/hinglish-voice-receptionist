import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/login-form";
import { HospitalFields } from "@/components/hospital-fields";
import { LoginEnded, LoginPage } from "@/components/login-page";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { pageAfterLogin } from "@/lib/login";
import { findUser, getPublicHospitals } from "@/lib/server/backend";

// Not linked from the patient pages. That only keeps them simple: the backend checks every request.
export const metadata: Metadata = { title: "Staff login", robots: { index: false } };

export default function StaffLoginPage({ searchParams }: PageProps<"/staff">) {
  return (
    <LoginPage
      title="Staff login"
      text="Manage your department’s appointments. Accounts are created by the clinic."
    >
      <StaffLogin searchParams={searchParams} />
    </LoginPage>
  );
}

async function StaffLogin({
  searchParams,
}: Pick<PageProps<"/staff">, "searchParams">) {
  const query = await searchParams;
  const next = pageAfterLogin("staff", query.next);
  if (await findUser().catch(() => null)) redirect(next);
  const hospitals = await getPublicHospitals();
  if (!hospitals?.length) {
    return (
      <p role="alert" className="rounded-lg bg-accent px-4 py-3 text-sm">
        {hospitals
          ? "No hospitals have been added yet."
          : "We could not load the hospitals right now. Please refresh the page in a moment."}
      </p>
    );
  }

  return (
    <>
      {query.ended && <LoginEnded />}
      <LoginForm path="/auth/login" next={next}>
        <HospitalFields
          // Only the names, because the form does not need the doctors.
          hospitals={hospitals.map(({ id, name, departments }) => ({
            id,
            name,
            departments: departments.map(({ id, name }) => ({ id, name })),
          }))}
        />
        <div className="flex flex-col gap-2">
          <Label htmlFor="email">Email</Label>
          <Input
            id="email"
            name="email"
            type="email"
            autoComplete="username"
            required
            maxLength={254}
            className="h-10"
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="password">Password</Label>
          <Input
            id="password"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            maxLength={200}
            className="h-10"
          />
        </div>
      </LoginForm>
    </>
  );
}
