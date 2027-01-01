import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Hinglish Voice Receptionist",
  description:
    "An AI receptionist that helps clinic patients book appointments in Hinglish.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="scheme-light-dark">
      <body className="bg-white text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
        {children}
      </body>
    </html>
  );
}
