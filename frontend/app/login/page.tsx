import type { Metadata } from "next";
import { HeartPulse } from "lucide-react";
import { redirect } from "next/navigation";
import { Suspense } from "react";
import { LoginForm } from "@/components/login-form";
import { findUser } from "@/lib/server/backend";

export const metadata: Metadata = { title: "Staff login" };

export default function LoginPage({ searchParams }: PageProps<"/login">) {
  return (
    <main className="flex min-h-dvh items-center justify-center bg-background px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex flex-col items-center gap-3 text-center">
          <span className="flex size-11 items-center justify-center rounded-xl bg-primary text-primary-foreground">
            <HeartPulse aria-hidden className="size-6" />
          </span>
          <div>
            <h1 className="text-xl font-semibold">Clinic staff login</h1>
            <p className="text-sm text-muted-foreground">
              Manage appointments booked by voice, chat and at the desk.
            </p>
          </div>
        </div>
        <Suspense>
          <SessionNotice searchParams={searchParams} />
        </Suspense>
        <LoginForm />
      </div>
    </main>
  );
}

async function SessionNotice({
  searchParams,
}: Pick<PageProps<"/login">, "searchParams">) {
  // If the backend is not running, still show the form, which explains the problem.
  const user = await findUser().catch(() => null);
  if (user) redirect("/dashboard");
  if (!(await searchParams).ended) return null;
  return (
    <p role="status" className="mb-4 rounded-lg bg-accent px-4 py-3 text-sm">
      Your login has ended. Please log in again.
    </p>
  );
}
