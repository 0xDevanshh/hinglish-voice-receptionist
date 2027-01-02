import Link from "next/link";
import { type ReactNode, Suspense } from "react";
import { ClinicLogo } from "@/components/patient/clinic-logo";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";

/** The frame around the patients' and the staff's login. */
export function LoginPage({
  title,
  text,
  children,
}: {
  title: string;
  text: string;
  children: ReactNode;
}) {
  return (
    <main className="flex min-h-dvh items-center justify-center px-4 py-10">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <div className="flex justify-center">
          <ClinicLogo />
        </div>
        <Card>
          <CardContent className="flex flex-col gap-4">
            <div>
              <h1 className="text-lg font-semibold">{title}</h1>
              <p className="text-sm text-muted-foreground">{text}</p>
            </div>
            <Suspense fallback={<Skeleton className="h-52 rounded-xl" />}>{children}</Suspense>
          </CardContent>
        </Card>
        <Link
          href="/"
          className="self-center rounded text-sm text-muted-foreground underline-offset-4 hover:underline"
        >
          Back to the home page
        </Link>
      </div>
    </main>
  );
}

export function LoginEnded() {
  return (
    <p role="status" className="rounded-lg bg-accent px-4 py-3 text-sm">
      Your login has ended. Please log in again.
    </p>
  );
}
