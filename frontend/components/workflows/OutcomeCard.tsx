"use client";

import { CheckCircle2, CircleDashed, Copy, Download, TriangleAlert } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { WorkflowStatus } from "@/lib/types";
import { cn, downloadJson } from "@/lib/utils";

export function OutcomeCard({
  status,
  result,
  workflowId,
}: {
  status: WorkflowStatus;
  result: Record<string, unknown> | null | undefined;
  workflowId: string;
}) {
  const [copied, setCopied] = useState(false);
  const complete = status === "COMPLETED";
  const failed = ["FAILED", "INTERRUPTED", "UNKNOWN_OUTCOME"].includes(status);
  const cancelled = status === "CANCELLED";
  const entries = result ? Object.entries(result) : [];

  return (
    <section
      aria-labelledby="workflow-outcome-title"
      className={cn(
        "rounded-2xl border p-4 sm:p-5",
        complete && "border-emerald-400/20 bg-emerald-400/[.035]",
        failed && "border-rose-400/20 bg-rose-400/[.04]",
        !complete && !failed && "border-white/[.07] bg-white/[.02]",
      )}
    >
      <div className="flex flex-wrap items-start gap-3">
        <div className={cn("grid size-9 shrink-0 place-items-center rounded-xl", complete ? "bg-emerald-400/10 text-emerald-300" : failed ? "bg-rose-400/10 text-rose-300" : "bg-white/[.04] text-zinc-500")}>
            {complete ? <CheckCircle2 className="size-4" /> : failed ? <TriangleAlert className="size-4" /> : cancelled ? <CircleDashed className="size-4" /> : <CircleDashed className="size-4 animate-spin" />}
        </div>
        <div className="min-w-0 flex-1">
          <div className="font-mono text-[9px] uppercase tracking-[.14em] text-zinc-600">Final outcome</div>
          <h2 id="workflow-outcome-title" className="mt-1 text-sm font-semibold text-zinc-100">
            {complete ? "Run completed successfully" : status === "UNKNOWN_OUTCOME" ? "Remote outcome is unknown" : status === "INTERRUPTED" ? "Run was interrupted" : failed ? "Run failed" : cancelled ? "Run cancelled" : status === "CANCELLING" ? "Cancellation requested" : "Outcome pending"}
          </h2>
          {!result && <p className="mt-1.5 text-xs leading-5 text-zinc-500">{status === "UNKNOWN_OUTCOME" ? "A mutating request may have reached the target. Verify the target system before retrying." : status === "INTERRUPTED" ? "The local worker stopped before it could finish. Review completed steps before starting another run." : failed ? "No structured failure outcome was recorded." : cancelled ? "Cooperative cancellation stopped remaining work; an in-flight request may have completed." : "APILoom will publish a structured result after execution finishes."}</p>}
        </div>
        {result && (
          <div className="flex gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={async () => {
                await navigator.clipboard.writeText(JSON.stringify(result, null, 2));
                setCopied(true);
                window.setTimeout(() => setCopied(false), 1_200);
              }}
            >
              <Copy className="size-3" /> {copied ? "Copied" : "Copy JSON"}
            </Button>
            <Button type="button" variant="outline" size="sm" onClick={() => downloadJson(result, `workflow-${workflowId}.json`)}>
              <Download className="size-3" /> Download JSON
            </Button>
          </div>
        )}
      </div>

      {entries.length > 0 && (
        <dl className="mt-4 grid gap-px overflow-hidden rounded-xl border border-white/[.06] bg-white/[.06] sm:grid-cols-2 lg:grid-cols-3">
          {entries.map(([key, value]) => (
            <div key={key} className="min-w-0 bg-[#0b0d13]/90 px-3.5 py-3">
              <dt className="font-mono text-[9px] uppercase tracking-[.1em] text-zinc-600">{key.replaceAll("_", " ")}</dt>
              <dd className={cn("mt-1.5 break-words text-xs leading-5", failed && ["error", "message", "failed_step"].includes(key) ? "text-rose-200" : "text-zinc-300")}>
                {typeof value === "string" ? value : JSON.stringify(value)}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}
