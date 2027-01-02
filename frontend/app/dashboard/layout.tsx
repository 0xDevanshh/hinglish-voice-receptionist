import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { AppSidebar } from "@/components/dashboard/app-sidebar";
import { NewAppointment } from "@/components/dashboard/new-appointment";
import { PageTitle } from "@/components/dashboard/page-title";
import { UserMenu } from "@/components/dashboard/user-menu";
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar";
import { Skeleton } from "@/components/ui/skeleton";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { clinicDate, formatDate } from "@/lib/format";
import { findUser } from "@/lib/server/backend";

export const metadata: Metadata = {
  title: { template: "%s | Clinic dashboard", default: "Clinic dashboard" },
};

/** The sidebar and top bar. They stay in place while the pages inside change. */
export default function DashboardLayout({ children }: LayoutProps<"/dashboard">) {
  return (
    <TooltipProvider>
      <SidebarProvider>
        <a
          href="#content"
          className="sr-only z-50 rounded-lg bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
        >
          Skip to content
        </a>
        <AppSidebar>
          <Suspense fallback={<Skeleton className="h-9 w-32" />}>
            <MyDepartment />
          </Suspense>
        </AppSidebar>
        <SidebarInset className="min-w-0">
          <header className="sticky top-0 z-10 flex h-16 items-center gap-2 border-b bg-card px-3 sm:gap-3 sm:px-6">
            <SidebarTrigger className="size-9" />
            <div className="min-w-0 flex-1">
              <PageTitle />
              <Suspense fallback={<Skeleton className="mt-1 h-3 w-32" />}>
                <Today />
              </Suspense>
            </div>
            <Suspense fallback={<Skeleton className="h-9 w-24" />}>
              <UserActions />
            </Suspense>
          </header>
          <div id="content" tabIndex={-1} className="flex-1 p-4 outline-none sm:p-6">
            {children}
          </div>
        </SidebarInset>
        <Toaster position="bottom-right" />
      </SidebarProvider>
    </TooltipProvider>
  );
}

async function Today() {
  await connection(); // Work out the date for each request, not once when building.
  return (
    <p className="truncate text-xs text-muted-foreground">
      {formatDate(clinicDate(new Date()))}
    </p>
  );
}

async function MyDepartment() {
  const user = await findUser().catch(() => null);
  return (
    <>
      <span className="block truncate font-semibold">{user?.department}</span>
      <span className="block truncate text-xs text-muted-foreground">{user?.hospital}</span>
    </>
  );
}

async function UserActions() {
  // The page does the real check and shows the error. Without a user, show no buttons.
  const user = await findUser().catch(() => null);
  if (!user) return null;
  return (
    <>
      {user.role === "staff" && <NewAppointment />}
      <UserMenu user={user} />
    </>
  );
}
