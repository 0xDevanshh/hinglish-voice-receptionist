import { Suspense } from "react";
import { BookingCards } from "@/components/patient/booking-card";
import { CallPanel } from "@/components/patient/call-panel";
import { CallProvider } from "@/components/patient/call-provider";
import { HomeHeader } from "@/components/patient/home-header";
import { HowItWorks, Phrases } from "@/components/patient/home-sections";
import { Notices } from "@/components/patient/notices";
import { DoctorsLoading, OurDoctors } from "@/components/patient/our-doctors";
import { Toaster } from "@/components/ui/sonner";
import { CLINIC_NAME } from "@/lib/clinic";

export default function Home() {
  return (
    <CallProvider>
      <HomeHeader />
      <main>
        <div className="bg-accent/60">
          <div className="mx-auto grid max-w-6xl items-center gap-8 px-4 py-8 lg:items-start sm:px-6 sm:py-12 lg:grid-cols-2 lg:gap-12 lg:py-16">
            <div className="flex min-w-0 flex-col gap-5 lg:pt-8">
              <h1 className="text-3xl font-bold tracking-tight text-balance sm:text-4xl lg:text-5xl">
                Book your doctor’s appointment, bas bol kar
              </h1>
              <p className="max-w-xl text-base text-muted-foreground sm:text-lg">
                Talk to our AI receptionist the way you talk at home, in Hinglish, Hindi or
                English. Find a free slot, then book, move or cancel your appointment.
              </p>
              <div className="hidden lg:block">
                <Notices />
              </div>
            </div>
            <div className="flex min-w-0 flex-col gap-4">
              <CallPanel />
              <BookingCards />
              <div className="lg:hidden">
                <Notices />
              </div>
            </div>
          </div>
        </div>
        <div className="mx-auto flex max-w-6xl flex-col gap-12 px-4 py-12 sm:px-6 sm:py-16">
          <HowItWorks />
          <Phrases />
          <section aria-labelledby="doctors-title">
            <h2 id="doctors-title" className="text-xl font-semibold sm:text-2xl">
              Our hospitals and doctors
            </h2>
            <Suspense fallback={<DoctorsLoading />}>
              <OurDoctors />
            </Suspense>
          </section>
        </div>
      </main>
      <footer className="border-t bg-card">
        <div className="mx-auto flex max-w-6xl flex-col gap-1 px-4 py-6 text-sm text-muted-foreground sm:px-6">
          <p className="font-medium text-foreground">{CLINIC_NAME}</p>
          <p>
            A demo project. The hospitals and their doctors are fictional, and the receptionist
            does not give medical advice. All times are Indian Standard Time.
          </p>
        </div>
      </footer>
      <Toaster position="top-center" />
    </CallProvider>
  );
}
