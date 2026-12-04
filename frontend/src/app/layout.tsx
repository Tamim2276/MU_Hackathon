import type { Metadata } from "next";
import { Suspense } from "react";

import { isMockMode } from "@/api/config";
import { LiveBanners } from "@/components/LiveBanners";
import { Nav, NavFallback } from "@/components/Nav";
import { QueryProvider } from "@/components/QueryProvider";
import { RoleProvider } from "@/components/RoleProvider";
import { ToastProvider } from "@/components/Toast";
import { LiveTopBar } from "@/components/LiveTopBar";

import "./globals.css";

// System font stack (no next/font/google): the build must work offline at the venue and in Docker.
export const metadata: Metadata = {
  title: "CHA-BAGAN OPS AI",
  description: "AI incident commander for a service mesh",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className="h-full antialiased">
      <body className="flex min-h-full flex-col bg-slate-50 text-slate-900">
        <RoleProvider>
          <QueryProvider>
            <ToastProvider>
              <LiveTopBar />
              <Suspense fallback={<NavFallback />}>
                <Nav />
              </Suspense>
              <LiveBanners mockData={isMockMode()} />
              <div className="flex-1">{children}</div>
            </ToastProvider>
          </QueryProvider>
        </RoleProvider>
      </body>
    </html>
  );
}
