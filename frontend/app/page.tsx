import { BackendStatus } from "@/components/backend-status";
import { ReceptionDesk } from "@/components/reception-desk";

export default function Home() {
  return (
    <div className="auto-theme bg-white text-zinc-900 scheme-light-dark dark:bg-zinc-950 dark:text-zinc-100">
    <main className="mx-auto flex h-dvh max-w-2xl flex-col gap-3 px-4 py-4 sm:py-8">
      <header className="flex flex-col gap-1">
        <h1 className="text-2xl font-bold sm:text-3xl">
          Hinglish Voice Receptionist
        </h1>
        <BackendStatus />
      </header>
      <p className="rounded-lg bg-amber-100 px-4 py-2 text-sm text-amber-950">
        Demo only. Please do not enter real patient details.
      </p>
      <ReceptionDesk />
    </main>
    </div>
  );
}
