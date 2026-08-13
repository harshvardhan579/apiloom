import type { Metadata } from "next";
import "@xyflow/react/dist/style.css";
import "./globals.css";
import { Providers } from "@/app/providers";
import { Header } from "@/components/layout/Header";
import { Sidebar } from "@/components/layout/Sidebar";

export const metadata: Metadata = {
  title: { default: "APILoom — Reusable API Runbooks", template: "%s · APILoom" },
  description: "Build an API workflow once, save it, and rerun the reviewed plan with new inputs.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className="dark">
      <body className="noise antialiased">
        <a href="#main-content" className="fixed left-3 top-3 z-[1000] -translate-y-24 rounded-lg bg-violet-300 px-4 py-2 text-sm font-semibold text-zinc-950 shadow-lg transition-transform focus:translate-y-0">Skip to main content</a>
        <Providers>
          <Header />
          <Sidebar />
          <main id="main-content" tabIndex={-1} className="min-h-screen pt-16 outline-none md:pl-[252px]">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
