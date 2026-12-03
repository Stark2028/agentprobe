import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "AgentProbe · Evaluation Console",
  description: "Evaluate agent outcomes, execution traces and recovery behavior.",
  icons: { icon: "/mark.svg" },
};

export default function Layout({children}: Readonly<{children: React.ReactNode}>) {
  return <html lang="en"><body><a className="skip" href="#main-content">Skip to content</a>{children}</body></html>;
}
