import { CheckCircle2, CircleDashed, XCircle } from "lucide-react";
import type { AssertionResult } from "@/lib/types";
import { assertionLabel, assertionSummary } from "@/lib/utils";

export function AssertionResults({ assertions }: { assertions: AssertionResult[] | undefined }) {
  const rows = assertions ?? [];
  const summary = assertionSummary(rows);

  if (!rows.length) {
    return (
      <div className="rounded-xl border border-dashed border-white/[.08] p-6 text-center text-xs text-zinc-600">
        <CircleDashed className="mx-auto mb-2 size-4 text-zinc-700" /> No business assertions for this step.
      </div>
    );
  }

  return (
    <div aria-label="Assertion results">
      <div className="mb-3 flex items-center gap-2 text-[10px]">
        <span className="rounded border border-emerald-400/15 bg-emerald-400/[.06] px-2 py-1 text-emerald-300">{summary.passed} passed</span>
        <span className="rounded border border-rose-400/15 bg-rose-400/[.06] px-2 py-1 text-rose-300">{summary.failed} failed</span>
      </div>
      <ul className="space-y-2">
        {rows.map((assertion) => (
          <li key={assertion.id} className={assertion.passed ? "rounded-xl border border-emerald-400/15 bg-emerald-400/[.035] p-3" : "rounded-xl border border-rose-400/20 bg-rose-400/[.05] p-3"}>
            <div className="flex items-start gap-2">
              {assertion.passed ? <CheckCircle2 className="mt-0.5 size-3.5 shrink-0 text-emerald-300" /> : <XCircle className="mt-0.5 size-3.5 shrink-0 text-rose-300" />}
              <div className="min-w-0">
                <div className={assertion.passed ? "font-mono text-[10px] text-emerald-200" : "font-mono text-[10px] text-rose-200"}>
                  {assertionLabel(assertion.path, assertion.operator, assertion.expected)}
                </div>
                <p className="mt-1 text-[10px] leading-4 text-zinc-500">{assertion.message}</p>
                {!assertion.passed && <p className="mt-1 font-mono text-[9px] text-zinc-600">Actual: {JSON.stringify(assertion.actual)}</p>}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
