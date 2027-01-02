import { ClipboardCheck, MessagesSquare, Mic, type LucideIcon } from "lucide-react";

const STEPS: { icon: LucideIcon; title: string; text: string }[] = [
  {
    icon: Mic,
    title: "Call without logging in",
    text: "Tap “Talk to receptionist” and allow the microphone. That is all you need.",
  },
  {
    icon: MessagesSquare,
    title: "Say what you need",
    text: "Tell us the hospital, department, doctor, day and time in Hinglish, Hindi or English. Then choose a 4-digit PIN, which keeps your appointments private.",
  },
  {
    icon: ClipboardCheck,
    title: "Say “haan” to confirm",
    text: "We read the details back to you. Nothing is booked until you agree. Later, log in with your number and PIN.",
  },
];

const PHRASES = [
  "City Hospital mein cardiology ka appointment chahiye",
  "Lotus Hospital mein bachchon ke doctor kab available hain?",
  "Meri appointment Friday ko shift kar dijiye",
  "मुझे अपनी appointment cancel करनी है",
  "I would like to see a doctor at Sunrise Hospital this week",
];

export function HowItWorks() {
  return (
    <section aria-labelledby="how-title">
      <h2 id="how-title" className="text-xl font-semibold sm:text-2xl">
        How it works
      </h2>
      <ol className="mt-5 grid gap-4 md:grid-cols-3">
        {STEPS.map(({ icon: Icon, title, text }, index) => (
          <li key={title} className="flex flex-col gap-3 rounded-2xl border bg-card p-5">
            <span className="flex size-10 items-center justify-center rounded-full bg-accent text-accent-foreground">
              <Icon aria-hidden className="size-5" />
            </span>
            <h3 className="font-medium">
              {index + 1}. {title}
            </h3>
            <p className="text-sm text-muted-foreground">{text}</p>
          </li>
        ))}
      </ol>
    </section>
  );
}

export function Phrases() {
  return (
    <section
      aria-labelledby="phrases-title"
      className="rounded-3xl border border-amber-200 bg-amber-50 p-5 sm:p-8"
    >
      <h2 id="phrases-title" className="text-xl font-semibold sm:text-2xl">
        You can say
      </h2>
      <ul className="mt-5 flex flex-wrap gap-2.5">
        {PHRASES.map((phrase) => (
          <li
            key={phrase}
            className="rounded-2xl border border-amber-200 bg-card px-4 py-2 text-sm"
          >
            “{phrase}”
          </li>
        ))}
      </ul>
    </section>
  );
}
