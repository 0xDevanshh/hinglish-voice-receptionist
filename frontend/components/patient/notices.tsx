import { AudioLines, FlaskConical, type LucideIcon, Siren } from "lucide-react";

const NOTICES: { icon: LucideIcon; title: string; text: string; colour: string }[] = [
  {
    icon: Siren,
    title: "Emergency?",
    text: "Call 112 or go to the nearest hospital now.",
    colour: "text-destructive",
  },
  {
    icon: FlaskConical,
    title: "Demo only.",
    text: "Please do not enter real patient details.",
    colour: "text-amber-700",
  },
  {
    icon: AudioLines,
    title: "Your voice, name and number",
    text: "are sent to Sarvam AI for processing. So is a PIN you say aloud, but not one you type. We do not record your voice.",
    colour: "text-primary",
  },
];

export function Notices() {
  return (
    <ul aria-label="Please note" className="flex flex-col gap-2.5 text-sm">
      {NOTICES.map(({ icon: Icon, title, text, colour }) => (
        <li key={title} className="flex items-start gap-2.5">
          <Icon aria-hidden className={`mt-0.5 size-4 shrink-0 ${colour}`} />
          <span>
            <strong className="font-semibold">{title}</strong> {text}
          </span>
        </li>
      ))}
    </ul>
  );
}
