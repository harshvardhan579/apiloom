"use client";

import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { Check, CircleAlert, Clock3, RotateCcw, TerminalSquare } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { assertionSummary, cn } from "@/lib/utils";
import type { ExecutionStep, StepStatus } from "@/lib/types";

export interface StepNodeData extends Record<string, unknown> {
  step: ExecutionStep;
  status: StepStatus;
  retryCount: number;
  targetPosition: Position;
  sourcePosition: Position;
  onInspect: () => void;
}

export type StepNode = Node<StepNodeData, "stepNode">;

const methodStyle: Record<string, string> = {
  GET: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
  POST: "border-blue-400/20 bg-blue-400/10 text-blue-300",
  PUT: "border-amber-400/20 bg-amber-400/10 text-amber-300",
  PATCH: "border-amber-400/20 bg-amber-400/10 text-amber-300",
  DELETE: "border-rose-400/20 bg-rose-400/10 text-rose-300",
};

const statusStyles: Record<StepStatus, string> = {
  PENDING: "border-amber-400/20 shadow-[0_0_28px_rgba(251,191,36,.06)]",
  RUNNING: "animate-pulse-ring border-cyan-400/45 shadow-[0_0_38px_rgba(34,211,238,.12)]",
  COMPLETED: "border-emerald-400/25 shadow-[0_0_26px_rgba(52,211,153,.06)]",
  FAILED: "border-rose-400/40 shadow-[0_0_34px_rgba(251,113,133,.1)]",
};

const statusIcon = {
  PENDING: Clock3,
  RUNNING: RotateCcw,
  COMPLETED: Check,
  FAILED: CircleAlert,
};

export function CustomStepNode({ data, selected }: NodeProps<StepNode>) {
  const { step, status, retryCount, targetPosition, sourcePosition, onInspect } = data;
  const StatusIcon = statusIcon[status];
  const assertions = assertionSummary(step.assertions);
  let host = step.url;
  try {
    host = new URL(step.url).host;
  } catch {
    // The backend retains the full URL for invalid-plan diagnostics.
  }

  return (
    <div
      role="button"
      tabIndex={0}
      aria-label={`Step ${step.step_order}: ${step.method} ${step.url}. Press Enter to inspect.`}
      onKeyDown={(event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          onInspect();
        }
      }}
      className={cn(
        "w-[260px] overflow-hidden rounded-xl border bg-[#0c0f17]/95 text-left backdrop-blur-xl outline-none transition-all focus-visible:ring-2 focus-visible:ring-violet-300",
        statusStyles[status],
        selected && "ring-2 ring-violet-400/50 ring-offset-2 ring-offset-[#080a0f]",
      )}
    >
      <Handle type="target" position={targetPosition} className="!size-2 !border-2 !border-[#0b0d13] !bg-zinc-500" />
      <div className="flex items-center gap-2 border-b border-white/[.06] px-3 py-2.5">
        <div className="grid size-6 place-items-center rounded-md bg-white/[.04] font-mono text-[10px] font-semibold text-zinc-400">
          {step.step_order}
        </div>
        <Badge className={cn("px-1.5", methodStyle[step.method] ?? methodStyle.GET)}>{step.method}</Badge>
        <div className="ml-auto flex items-center gap-1.5">
          {assertions.total > 0 && (
            <span className={assertions.failed ? "font-mono text-[9px] text-rose-300" : "font-mono text-[9px] text-emerald-300"} aria-label={`${assertions.passed} assertions passed, ${assertions.failed} failed`}>
              {assertions.passed}✓{assertions.failed ? ` ${assertions.failed}✕` : ""}
            </span>
          )}
          {retryCount > 0 && (
            <span className="flex items-center gap-1 font-mono text-[9px] text-amber-400">
              <RotateCcw className="size-2.5" /> {retryCount}
            </span>
          )}
          <StatusIcon className={cn("size-3.5", status === "RUNNING" && "animate-spin text-cyan-300", status === "COMPLETED" && "text-emerald-300", status === "FAILED" && "text-rose-300", status === "PENDING" && "text-amber-300")} />
        </div>
      </div>
      <div className="px-3 py-3">
        <div className="truncate text-xs font-medium text-zinc-200">{host}</div>
        <div className="mt-1.5 truncate font-mono text-[9px] text-zinc-600">{step.url}</div>
      </div>
      <div className="flex items-center border-t border-white/[.05] px-3 py-2 font-mono text-[9px] text-zinc-600">
        <TerminalSquare className="mr-1.5 size-3 text-zinc-700" />
        {step.response_status ? `HTTP ${step.response_status}` : status === "RUNNING" ? "Awaiting response" : "Not executed"}
        <span className="ml-auto text-zinc-700">Inspect ↗</span>
      </div>
      <Handle type="source" position={sourcePosition} className="!size-2 !border-2 !border-[#0b0d13] !bg-violet-400" />
    </div>
  );
}
