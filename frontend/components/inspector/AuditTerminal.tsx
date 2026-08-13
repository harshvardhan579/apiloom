"use client";

import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "framer-motion";
import { ChevronDown, Circle, Maximize2, Terminal } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { cn, formatTimestamp } from "@/lib/utils";
import type { WorkflowStatus } from "@/lib/types";

const levelStyles = {
  INFO: "text-cyan-300",
  WARN: "text-amber-300",
  ERROR: "text-rose-300",
};

export function AuditTerminal({ workflowId, status }: { workflowId: string; status: WorkflowStatus }) {
  const [expanded, setExpanded] = useState(true);
  const viewportRef = useRef<HTMLDivElement>(null);
  const active = status === "PENDING" || status === "RUNNING" || status === "CANCELLING";
  const panelId = `workflow-${workflowId}-audit-events`;
  const logs = useQuery({
    queryKey: ["workflow-logs", workflowId],
    queryFn: () => api.getWorkflowLogs(workflowId),
    refetchInterval: active ? 1_000 : false,
  });

  useEffect(() => {
    const viewport = viewportRef.current;
    if (viewport) viewport.scrollTop = viewport.scrollHeight;
  }, [logs.data]);

  return (
    <div className="overflow-hidden rounded-xl border border-white/[.08] bg-[#06080c] shadow-[0_20px_60px_rgba(0,0,0,.25)]">
      <button
        type="button"
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
        aria-controls={panelId}
        className="flex h-11 w-full items-center gap-2 border-b border-white/[.06] px-4 text-left"
      >
        <div className="flex gap-1.5">
          <Circle className="size-2.5 fill-rose-400/80 text-rose-400/80" />
          <Circle className="size-2.5 fill-amber-400/80 text-amber-400/80" />
          <Circle className="size-2.5 fill-emerald-400/80 text-emerald-400/80" />
        </div>
        <Terminal className="ml-2 size-3.5 text-zinc-500" />
        <span className="font-mono text-[10px] uppercase tracking-[.12em] text-zinc-500">Audit stream</span>
        {active && (
          <span className="ml-2 flex items-center gap-1.5 font-mono text-[9px] text-cyan-300">
            <span className="size-1.5 animate-pulse rounded-full bg-cyan-300" /> live
          </span>
        )}
        <span className="ml-auto font-mono text-[9px] text-zinc-700">{logs.data?.length ?? 0} events</span>
        {expanded ? <ChevronDown className="size-3.5 text-zinc-600" /> : <Maximize2 className="size-3.5 text-zinc-600" />}
      </button>
      <AnimatePresence initial={false}>
        {expanded && (
          <motion.div
            id={panelId}
            initial={{ height: 0 }}
            animate={{ height: 240 }}
            exit={{ height: 0 }}
            transition={{ duration: 0.25 }}
            className="overflow-hidden"
          >
            <div ref={viewportRef} className="h-60 overflow-y-auto p-4 font-mono text-[11px] leading-6">
              {logs.isLoading && <div className="text-zinc-700">Connecting to audit stream…</div>}
              {logs.isError && <div className="text-rose-300">[ERROR] Unable to read audit events.</div>}
              {logs.data?.map((log) => (
                <div key={log.id} className="group flex gap-3 hover:bg-white/[.015]">
                  <span className="shrink-0 text-zinc-700">{formatTimestamp(log.timestamp)}</span>
                  <span className={cn("w-12 shrink-0", levelStyles[log.level])}>[{log.level}]</span>
                  <span className="text-zinc-400 group-hover:text-zinc-300">{log.message}</span>
                </div>
              ))}
              {active && <span className="mt-1 inline-block h-3 w-1.5 animate-pulse bg-violet-400" />}
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
