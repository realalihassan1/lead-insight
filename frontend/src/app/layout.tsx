import type { Metadata } from "next";
import type { ReactNode } from "react";
//@ts-ignore
import "./globals.css";
import Providers from "./providers";

export const metadata: Metadata = {
  title: "ONEXA Insight",
  description: "AI-Powered Business Automation Intelligence",
  applicationName: "ONEXA Insight",
  icons: {
    icon: "/onexa-logo.png",
    shortcut: "/onexa-logo.png",
    apple: "/onexa-logo.png",
  },
  openGraph: {
    title: "ONEXA Insight",
    description: "AI-Powered Business Automation Intelligence",
    siteName: "ONEXA Insight",
    type: "website",
  },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body cz-shortcut-listen="true"><Providers>{children}</Providers></body>
    </html>
  );
}
