"use client";

import { useQuery } from "@tanstack/react-query";
import { Activity, Braces, Cable, ChevronRight, Clock3, LayoutDashboard, Network, Plus } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";
import { cn, relativeTime, shortId } from "@/lib/utils";
import { useStudioStore } from "@/lib/store";
import { ScrollArea } from "@/components/ui/scroll-area";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { StatusBadge } from "@/components/status-badge";

function SidebarBody({ onNavigate }: { onNavigate?: () => void }) {
  const pathname = usePathname();
  const workflows = useQuery({
    queryKey: ["workflows"],
    queryFn: api.listWorkflows,
    refetchInterval: (query) => {
      const active = query.state.data?.some((workflow) => ["PENDING", "RUNNING", "CANCELLING"].includes(workflow.status));
      return active ? 1_500 : 8_000;
    },
  });

  return (
    <div className="flex h-full flex-col bg-[#090a0f]">
      <div className="p-3">
        <Link
          href="/#create"
          onClick={onNavigate}
          className="flex h-10 items-center justify-center gap-2 rounded-lg bg-violet-500 text-sm font-medium text-white shadow-[0_10px_28px_rgba(124,92,255,.22)] transition hover:bg-violet-400"
        >
          <Plus className="size-4" />
          New runbook
        </Link>
        <Link
          href="/connections"
          onClick={onNavigate}
          className={cn(
            "flex h-9 items-center gap-3 rounded-lg px-3 text-sm transition",
            pathname === "/connections" ? "bg-white/[.07] text-zinc-100" : "text-zinc-500 hover:bg-white/[.04] hover:text-zinc-300",
          )}
        >
          <Cable className="size-4" /> Connections
        </Link>
      </div>

      <nav className="space-y-1 px-3 pb-3">
        <Link
          href="/"
          onClick={onNavigate}
          className={cn(
            "flex h-9 items-center gap-3 rounded-lg px-3 text-sm transition",
            pathname === "/" ? "bg-white/[.07] text-zinc-100" : "text-zinc-500 hover:bg-white/[.04] hover:text-zinc-300",
          )}
        >
          <LayoutDashboard className="size-4" /> My Runbooks
        </Link>
        <div className="flex h-9 items-center gap-3 rounded-lg px-3 text-sm text-zinc-500">
          <Network className="size-4" /> Executions
          <span className="ml-auto rounded bg-white/[.05] px-1.5 py-0.5 font-mono text-[9px] text-zinc-600">LIVE</span>
        </div>
      </nav>

      <div className="flex items-center justify-between px-5 py-3">
        <span className="font-mono text-[10px] font-medium uppercase tracking-[.16em] text-zinc-600">Recent runs</span>
        <Clock3 className="size-3 text-zinc-700" />
      </div>

      <ScrollArea className="min-h-0 flex-1 px-2">
        <div className="space-y-1 pb-4">
          {workflows.isLoading &&
            Array.from({ length: 4 }).map((_, index) => (
              <div key={index} className="mx-1 h-[72px] animate-pulse rounded-xl bg-white/[.025]" />
            ))}
          {workflows.isError && (
            <div className="mx-2 rounded-xl border border-rose-400/10 bg-rose-400/[.04] p-3 text-xs leading-relaxed text-rose-300/70">
              History appears when the API reconnects.
            </div>
          )}
          {workflows.data?.map((workflow) => {
            const active = pathname.includes(workflow.id);
            return (
              <Link
                key={workflow.id}
                href={`/workflows/${workflow.id}`}
                onClick={onNavigate}
                className={cn(
                  "group block rounded-xl border px-3 py-2.5 transition",
                  active
                    ? "border-violet-400/20 bg-violet-500/[.07]"
                    : "border-transparent hover:border-white/[.06] hover:bg-white/[.025]",
                )}
              >
                <div className="flex items-center gap-2">
                  <StatusBadge status={workflow.status} compact />
                  <span className="font-mono text-[10px] text-zinc-600">{shortId(workflow.id)}</span>
                  <ChevronRight className="ml-auto size-3 text-zinc-700 transition group-hover:translate-x-0.5 group-hover:text-zinc-400" />
                </div>
                <p className="mt-2 line-clamp-2 text-[11px] leading-[1.45] text-zinc-400">{workflow.user_prompt}</p>
                <div className="mt-2 flex items-center gap-2 text-[9px] text-zinc-600">
                  <span>{relativeTime(workflow.created_at)}</span>
                  <span className="size-0.5 rounded-full bg-zinc-700" />
                  <span>{workflow.step_count} steps</span>
                </div>
              </Link>
            );
          })}
          {workflows.data?.length === 0 && (
            <div className="mx-2 py-8 text-center">
              <Braces className="mx-auto size-5 text-zinc-800" />
              <p className="mt-2 text-xs text-zinc-600">No workflows yet</p>
            </div>
          )}
        </div>
      </ScrollArea>

      <div className="m-3 rounded-xl border border-white/[.08] bg-white/[.025] p-3">
        <div className="flex items-center gap-2 text-[10px] font-medium text-zinc-300">
          <Activity className="size-3.5 text-cyan-300" /> Local runtime
        </div>
        <p className="mt-2 text-[10px] leading-4 text-zinc-400">Use the readiness control in the header for live API, database, and configuration checks.</p>
      </div>
    </div>
  );
}

export function Sidebar() {
  const open = useStudioStore((state) => state.sidebarOpen);
  const setOpen = useStudioStore((state) => state.setSidebarOpen);
  return (
    <>
      <aside className="fixed bottom-0 left-0 top-16 z-30 hidden w-[252px] border-r border-white/[.07] md:block">
        <SidebarBody />
      </aside>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent className="left-0 right-auto max-w-[280px] border-l-0 border-r p-0 md:hidden">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <SidebarBody onNavigate={() => setOpen(false)} />
        </SheetContent>
      </Sheet>
    </>
  );
}
