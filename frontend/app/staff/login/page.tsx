import type { Metadata } from "next";
import { redirect } from "next/navigation";
import { LoginForm } from "@/components/login-form";
import { LoginEnded, LoginPage } from "@/components/login-page";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { pageAfterLogin } from "@/lib/login";
import { findUser } from "@/lib/server/backend";

// Not linked from the patient pages. That only keeps them simple: the backend checks every request.
export const metadata: Metadata = { title: "Staff login", robots: { index: false } };

export default function StaffLoginPage({ searchParams }: PageProps<"/staff/login">) {
  return (
    <LoginPage
      title="Staff login"
      text="Manage the clinic’s appointments. Accounts are created by the clinic."
    >
      <StaffLogin searchParams={searchParams} />
    </LoginPage>
  );
}

async function StaffLogin({
  searchParams,
}: Pick<PageProps<"/staff/login">, "searchParams">) {
  const query = await searchParams;
  const next = pageAfterLogin("staff", query.next);
  if (await findUser().catch(() => null)) redirect(next);

  return (
    <>
      {query.ended && <LoginEnded />}
      <LoginForm path="/auth/login" next={next}>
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
