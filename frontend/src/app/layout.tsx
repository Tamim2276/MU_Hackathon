import type { Metadata } from "next";
import "./globals.css";

// System font stack (no next/font/google): the build must work offline at the venue and in Docker.
export const metadata: Metadata = {
  title: "CHA-BAGAN OPS AI",
  description: "AI incident commander for a service mesh",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
