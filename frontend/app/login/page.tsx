import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/login-form";
import { LoginEnded, LoginPage } from "@/components/login-page";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { pageAfterLogin } from "@/lib/login";
import { findPatient } from "@/lib/server/backend";

export const metadata: Metadata = { title: "My appointments: login" };

export default function PatientLoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <LoginPage
      title="See your appointments"
      text="Use the mobile number and PIN from your booking call."
    >
      <PatientLogin searchParams={searchParams} />
    </LoginPage>
  );
}

async function PatientLogin({ searchParams }: Pick<PageProps<"/login">, "searchParams">) {
  const query = await searchParams;
  const next = pageAfterLogin("patient", query.next);
  // If the backend is not running, still show the form, which explains the problem.
  if (await findPatient().catch(() => null)) redirect(next);

  return (
    <>
      {query.ended && <LoginEnded />}
      <LoginForm path="/patient/auth/login" next={next}>
        <div className="flex flex-col gap-2">
          <Label htmlFor="phone">Mobile number</Label>
          <Input
            id="phone"
            name="phone"
            type="tel"
            inputMode="tel"
            autoComplete="tel-national"
            required
            maxLength={20}
            className="h-10"
          />
        </div>
        <div className="flex flex-col gap-2">
          <Label htmlFor="pin">4-digit PIN</Label>
          <Input
            id="pin"
            name="pin"
            type="password"
            inputMode="numeric"
            autoComplete="off"
            pattern="[0-9]{4}"
            title="4 digits"
            required
            maxLength={4}
            className="h-10 tracking-[0.5em]"
          />
        </div>
      </LoginForm>
      <p className="text-sm text-muted-foreground">
        New here? You choose your PIN when you book in a call. If you forgot it, the clinic’s
        staff can give you a new one.
      </p>
    </>
  );
}
