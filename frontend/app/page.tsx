import { BackendStatus } from "@/components/backend-status";

export default function Home() {
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-4 px-6 py-16">
      <h1 className="text-3xl font-bold sm:text-4xl">
        Hinglish Voice Receptionist
      </h1>
      <p className="text-lg text-zinc-700 dark:text-zinc-300">
        An AI receptionist that helps clinic patients book appointments in
        Hinglish.
      </p>
      <BackendStatus />
    </main>
  );
}
