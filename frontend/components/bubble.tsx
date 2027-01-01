export type Speaker = "patient" | "receptionist";

export function Bubble({
  from,
  text,
  note,
}: {
  from: Speaker;
  text: string;
  note?: string;
}) {
  const isPatient = from === "patient";
  return (
    <p
      className={`max-w-[85%] rounded-2xl px-4 py-2 break-words whitespace-pre-wrap ${
        isPatient
          ? "self-end bg-teal-800 text-white"
          : "self-start bg-zinc-100 dark:bg-zinc-800"
      }`}
    >
      <span className="sr-only">{isPatient ? "You: " : "Receptionist: "}</span>
      {text}
      {note && <span className="block text-sm italic">{note}</span>}
    </p>
  );
}
