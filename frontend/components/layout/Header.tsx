"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Command, Menu, RadioTower, XCircle } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { useStudioStore } from "@/lib/store";

export function Header() {
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const setSidebarOpen = useStudioStore((state) => state.setSidebarOpen);
  const readiness = useQuery({
    queryKey: ["readiness"],
    queryFn: api.readiness,
    refetchInterval: 5_000,
    retry: 1,
  });
  const operational = readiness.data?.status === "ready";
  const warnings = readiness.data?.warnings ?? [];
  const warningCount = warnings.length;

  return (
    <header className="fixed inset-x-0 top-0 z-40 flex h-16 items-center border-b border-white/[.07] bg-[#08090e]/90 px-4 backdrop-blur-2xl md:px-5">
      <div className="flex min-w-0 items-center gap-1.5 sm:gap-3 md:w-[232px]">
        <Button
          variant="ghost"
          size="icon"
          className="md:hidden"
          onClick={() => setSidebarOpen(true)}
          aria-label="Open navigation"
        >
          <Menu className="size-4" />
        </Button>
        <Link href="/" className="group flex min-w-0 items-center gap-2.5">
          <div className="relative grid size-8 place-items-center overflow-hidden rounded-lg border border-violet-400/25 bg-violet-500/10 shadow-[0_0_24px_rgba(124,92,255,.13)]">
            <Command className="size-4 text-violet-300 transition-transform group-hover:scale-110" />
            <div className="absolute inset-x-1 bottom-0 h-px bg-gradient-to-r from-transparent via-violet-300/80 to-transparent" />
          </div>
          <div className="hidden leading-none min-[360px]:block">
            <div className="text-sm font-semibold tracking-[-.02em] text-zinc-100">APILoom</div>
            <div className="mt-1 font-mono text-[9px] uppercase tracking-[.18em] text-zinc-600">Runbook Studio</div>
          </div>
        </Link>
      </div>

      <div className="ml-auto flex shrink-0 items-center gap-1.5 sm:gap-3">
        <button
          type="button"
          onClick={() => setDiagnosticsOpen((open) => !open)}
          aria-expanded={diagnosticsOpen}
          aria-controls="readiness-diagnostics"
          aria-label={`${operational ? "Ready" : readiness.isLoading ? "Checking readiness" : "Not ready"}. Show readiness diagnostics`}
          className={cn(
            "flex items-center gap-2 rounded-full border p-2 font-mono text-[10px] outline-none focus-visible:ring-2 focus-visible:ring-violet-300 sm:px-3 sm:py-1.5",
            operational
              ? "border-emerald-400/15 bg-emerald-400/[.06] text-emerald-300"
              : "border-rose-400/15 bg-rose-400/[.06] text-rose-300",
          )}
          title="Show readiness diagnostics"
        >
          <span className="relative flex size-2">
            {operational && <span className="absolute inline-flex size-full animate-ping rounded-full bg-emerald-400 opacity-50" />}
            <span className={cn("relative inline-flex size-2 rounded-full", operational ? "bg-emerald-400" : "bg-rose-400")} />
          </span>
          <span className="hidden sm:inline">{operational ? `Ready${warningCount ? ` · ${warningCount} warning${warningCount === 1 ? "" : "s"}` : ""}` : readiness.isLoading ? "Checking readiness" : "Not ready"}</span>
        </button>
        <div className="hidden h-5 w-px bg-white/[.08] sm:block" />
        <div className="hidden items-center gap-2 text-zinc-500 sm:flex">
          <RadioTower className="size-3.5 text-cyan-400/80" />
          <span className="hidden font-mono text-[10px] uppercase tracking-[.12em] lg:inline">Live telemetry</span>
        </div>
        <div className="hidden size-8 place-items-center rounded-full border border-white/10 bg-gradient-to-br from-zinc-700 to-zinc-900 text-[10px] font-semibold text-zinc-300 min-[360px]:grid">
          AL
        </div>
      </div>
      {diagnosticsOpen && (
        <div id="readiness-diagnostics" className="absolute right-4 top-[calc(100%+.5rem)] w-[min(24rem,calc(100vw-2rem))] rounded-xl border border-white/15 bg-[#0b0d14] p-4 shadow-2xl" role="region" aria-label="Configuration and readiness diagnostics">
          <div className="flex items-center gap-2">
            {operational ? <CheckCircle2 className="size-4 text-emerald-300" /> : <XCircle className="size-4 text-rose-300" />}
            <h2 className="text-sm font-semibold text-zinc-100">Readiness diagnostics</h2>
          </div>
          {readiness.isError && <p role="alert" className="mt-3 text-xs leading-5 text-rose-200">The frontend proxy could not reach a ready backend. Confirm the API and database are running, then retry.</p>}
          {readiness.data && (
            <>
              <dl className="mt-3 space-y-2">
                {Object.entries(readiness.data.checks).map(([name, value]) => (
                  <div key={name} className="flex items-center justify-between gap-3 rounded-lg bg-white/[.035] px-3 py-2 text-xs">
                    <dt className="text-zinc-300">{name.replaceAll("_", " ")}</dt>
                    <dd className={value === true || value === "ready" ? "text-emerald-200" : "text-amber-200"}>{String(value)}</dd>
                  </div>
                ))}
              </dl>
              {warnings.length > 0 && (
                <ul className="mt-3 space-y-2">
                  {warnings.map((warning) => <li key={warning} className="flex items-start gap-2 text-[11px] leading-5 text-amber-100"><AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {warning}</li>)}
                </ul>
              )}
            </>
          )}
          <Button type="button" variant="ghost" size="sm" className="mt-3 w-full" onClick={() => void readiness.refetch()}>Run checks again</Button>
        </div>
      )}
    </header>
  );
}
