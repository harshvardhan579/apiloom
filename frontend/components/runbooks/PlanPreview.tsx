import { AlertOctagon, AlertTriangle, ArrowDown, Braces, CheckCircle2, ChevronDown, GitBranch, Globe2, Map as MapIcon, RotateCcw, ShieldCheck } from "lucide-react";
import { MethodBadge } from "@/components/runbooks/MethodBadge";
import type { RunbookRisk, WorkflowPlan } from "@/lib/types";
import { assertionLabel } from "@/lib/utils";

function originOf(url: string): string | null {
  try {
    return new URL(url).origin;
  } catch {
    return null;
  }
}

export function PlanPreview({ plan, risk }: { plan: WorkflowPlan; risk: RunbookRisk }) {
  const stepOrigins = new Map(plan.steps.map((step) => [step.step_order, originOf(step.url)]));
  const crossOriginSteps = plan.steps.filter((step) =>
    step.depends_on.some((dependency) => {
      const source = stepOrigins.get(dependency);
      const destination = stepOrigins.get(step.step_order);
      return Boolean(source && destination && source !== destination);
    }),
  );
  return (
    <div className="min-w-0 space-y-4" aria-label="Generated workflow plan">
      <div
        className={
          risk.requires_confirmation
            ? "rounded-xl border border-amber-400/20 bg-amber-400/[.055] p-4"
            : "rounded-xl border border-emerald-400/15 bg-emerald-400/[.045] p-4"
        }
      >
        <div className="flex items-start gap-3">
          {risk.requires_confirmation ? (
            <AlertTriangle className="mt-0.5 size-4 shrink-0 text-amber-300" />
          ) : (
            <ShieldCheck className="mt-0.5 size-4 shrink-0 text-emerald-300" />
          )}
          <div>
            <div className="text-xs font-medium text-zinc-200">
              {risk.requires_confirmation ? "Confirmation required before every run" : "Read-only plan"}
            </div>
            <p className="mt-1 text-[11px] leading-5 text-zinc-500">
              {risk.requires_confirmation
                ? `Steps ${risk.mutating_steps.join(", ")} can change remote data. APILoom will ask you to confirm before execution.`
                : "This plan only uses GET requests and can run without a mutation confirmation."}
            </p>
          </div>
        </div>
      </div>

      {crossOriginSteps.length > 0 && (
        <div role="alert" className="rounded-xl border border-rose-400/30 bg-rose-400/[.08] p-4">
          <div className="flex items-start gap-3">
            <AlertOctagon className="mt-0.5 size-4 shrink-0 text-rose-200" />
            <div>
              <div className="text-xs font-semibold text-rose-100">Potential cross-origin data flow</div>
              <p className="mt-1 text-[11px] leading-5 text-rose-100/75">Steps {crossOriginSteps.map((step) => step.step_order).join(", ")} depend on responses from a different origin. The resolved review identifies the exact values before execution.</p>
            </div>
          </div>
        </div>
      )}

      <section className="min-w-0 rounded-xl border border-white/[.07] bg-black/15 p-4" aria-labelledby="plan-inputs-heading">
        <div className="flex items-center justify-between gap-3">
          <h3 id="plan-inputs-heading" className="flex items-center gap-2 text-xs font-medium text-zinc-300">
            <Braces className="size-3.5 text-violet-300" /> Reusable inputs
          </h3>
          <span className="font-mono text-[9px] text-zinc-600">{plan.inputs.length} defined</span>
        </div>
        {plan.inputs.length ? (
          <div className="mt-3 grid gap-2 sm:grid-cols-2">
            {plan.inputs.map((input) => (
              <div key={input.name} className="rounded-lg border border-white/[.06] bg-white/[.02] p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-medium text-zinc-200">{input.label}</span>
                  <span className="rounded bg-white/[.06] px-1.5 py-0.5 font-mono text-[9px] text-zinc-300">{input.type ?? "legacy/untyped"}</span>
                  {input.required && <span className="text-[9px] uppercase tracking-wide text-rose-300">Required</span>}
                </div>
                <code className="mt-1.5 block text-[10px] text-violet-300">{"{{input."}{input.name}{"}}"}</code>
                {input.description && <p className="mt-2 text-[10px] leading-4 text-zinc-600">{input.description}</p>}
                {input.default !== null && (
                  <p className="mt-1.5 text-[10px] text-zinc-600">Default: <span className="text-zinc-400">{String(input.default)}</span></p>
                )}
                {(input.enum?.length || input.minimum != null || input.maximum != null || input.min_length != null || input.max_length != null || input.format || input.pattern) && (
                  <p className="mt-1.5 break-words text-[10px] leading-4 text-zinc-400">
                    Constraints: {[
                      input.enum?.length ? `one of ${input.enum.map(String).join(", ")}` : null,
                      input.minimum != null ? `min ${input.minimum}` : null,
                      input.maximum != null ? `max ${input.maximum}` : null,
                      input.min_length != null ? `min length ${input.min_length}` : null,
                      input.max_length != null ? `max length ${input.max_length}` : null,
                      input.format ? `format ${input.format}` : null,
                      input.pattern ? `pattern ${input.pattern}` : null,
                    ].filter(Boolean).join(" · ")}
                  </p>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="mt-3 text-xs text-zinc-600">This plan has no values to fill in at run time.</p>
        )}
      </section>

      <section className="min-w-0" aria-labelledby="plan-steps-heading">
        <div className="flex flex-wrap items-center gap-3">
          <h3 id="plan-steps-heading" className="flex items-center gap-2 text-xs font-medium text-zinc-300">
            <GitBranch className="size-3.5 text-cyan-300" /> Ordered steps
          </h3>
          <div className="flex flex-wrap gap-1.5">
            {risk.methods.map((method) => <MethodBadge key={method} method={method} />)}
          </div>
          <div className="ml-auto flex flex-wrap items-center gap-1.5 text-[10px] text-zinc-600">
            <Globe2 className="size-3" /> {risk.domains.join(", ") || "No domains"}
          </div>
        </div>
        <ol className="mt-3 space-y-2">
          {plan.steps.map((step, index) => (
            <li key={step.step_order}>
              <div className="rounded-xl border border-white/[.07] bg-[#0a0c12]/80 p-4">
                <div className="flex min-w-0 items-start gap-3">
                  <div className="grid size-7 shrink-0 place-items-center rounded-lg border border-white/[.08] bg-white/[.035] font-mono text-[10px] text-zinc-400">
                    {step.step_order}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <MethodBadge method={step.method} />
                      <span className="text-xs font-medium text-zinc-200">{step.description}</span>
                    </div>
                    <code className="mt-2 block overflow-x-auto whitespace-nowrap text-[10px] text-zinc-500">{step.url}</code>
                    <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[9px] uppercase tracking-wide text-zinc-700">
                      <span>{Object.keys(step.headers).length} headers</span>
                      <span>{Object.keys(step.payload).length} payload fields</span>
                      <span>
                        {step.depends_on.length ? `Depends on ${step.depends_on.map((value) => `step ${value}`).join(", ")}` : "No dependencies"}
                      </span>
                    </div>
                    <div className="mt-2 flex items-center gap-2 text-[10px] text-zinc-400">
                      <RotateCcw className="size-3" />
                      {step.retry_policy?.enabled
                        ? `${step.retry_policy.max_attempts} attempts${step.retry_policy.idempotency_strategy ? ` · ${step.retry_policy.idempotency_strategy}` : ""}`
                        : ["GET", "HEAD", "OPTIONS"].includes(step.method)
                          ? "Safe method · transient retries may apply within the configured limit"
                          : step.allow_mutation_retry && step.idempotent
                            ? "Explicit idempotent mutation retry enabled"
                            : "Mutating request · no automatic retry"}
                    </div>
                    <details className="group mt-3 rounded-lg border border-white/[.07] bg-white/[.02] p-3">
                      <summary className="flex cursor-pointer list-none items-center gap-2 text-[10px] font-medium text-zinc-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300">
                        <ChevronDown className="size-3 transition group-open:rotate-180" /> Complete request template
                      </summary>
                      <dl className="mt-3 space-y-3">
                        <div><dt className="font-mono text-[9px] uppercase tracking-wide text-zinc-400">URL template</dt><dd className="mt-1 break-all font-mono text-[10px] text-zinc-200">{step.url}</dd></div>
                        <div><dt className="font-mono text-[9px] uppercase tracking-wide text-zinc-400">Headers</dt><dd><pre className="mt-1 max-h-44 overflow-auto whitespace-pre-wrap break-all rounded bg-black/30 p-2 font-mono text-[10px] text-zinc-300">{JSON.stringify(step.headers, null, 2)}</pre></dd></div>
                        <div><dt className="font-mono text-[9px] uppercase tracking-wide text-zinc-400">Full payload</dt><dd><pre className="mt-1 max-h-56 overflow-auto whitespace-pre-wrap break-all rounded bg-black/30 p-2 font-mono text-[10px] text-zinc-300">{JSON.stringify(step.payload, null, 2)}</pre></dd></div>
                        <div><dt className="font-mono text-[9px] uppercase tracking-wide text-zinc-400">Retry policy</dt><dd><pre className="mt-1 whitespace-pre-wrap break-all rounded bg-black/30 p-2 font-mono text-[10px] text-zinc-300">{JSON.stringify(step.retry_policy ?? { safe_method: ["GET", "HEAD", "OPTIONS"].includes(step.method), allow_mutation_retry: step.allow_mutation_retry ?? false, declared_idempotent: step.idempotent ?? false }, null, 2)}</pre></dd></div>
                      </dl>
                    </details>
                    {(step.assertions?.length ?? 0) > 0 && (
                      <div className="mt-3 border-t border-white/[.05] pt-3">
                        <div className="mb-2 font-mono text-[9px] uppercase tracking-[.12em] text-zinc-600">Business assertions</div>
                        <ul className="space-y-1.5">
                          {step.assertions?.map((assertion, assertionIndex) => (
                            <li key={`${assertion.path}-${assertion.operator}-${assertionIndex}`} className="flex items-start gap-2 text-[10px] leading-4 text-emerald-300/80">
                              <CheckCircle2 className="mt-0.5 size-3 shrink-0" />
                              <span className="min-w-0 break-words"><code>{assertionLabel(assertion.path, assertion.operator, assertion.expected)}</code>{assertion.description ? <span className="text-zinc-600"> — {assertion.description}</span> : null}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </div>
                </div>
              </div>
              {index < plan.steps.length - 1 && <ArrowDown className="mx-auto my-1 size-3 text-zinc-800" aria-hidden="true" />}
            </li>
          ))}
        </ol>
      </section>

      <section className="min-w-0 rounded-xl border border-white/[.07] bg-black/15 p-4" aria-labelledby="output-mapping-heading">
        <div className="flex items-center gap-2">
          <MapIcon className="size-3.5 text-violet-300" />
          <h3 id="output-mapping-heading" className="text-xs font-medium text-zinc-300">Final output mapping</h3>
        </div>
        {Object.keys(plan.output_mapping ?? {}).length ? (
          <dl className="mt-3 grid gap-2 sm:grid-cols-2">
            {Object.entries(plan.output_mapping ?? {}).map(([key, value]) => (
              <div key={key} className="min-w-0 rounded-lg border border-white/[.06] bg-white/[.02] p-3">
                <dt className="text-[10px] text-zinc-500">{key}</dt>
                <dd className="mt-1 overflow-x-auto font-mono text-[10px] text-violet-300">{typeof value === "string" ? value : JSON.stringify(value)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="mt-3 text-xs leading-5 text-zinc-600">The final step response becomes the structured outcome.</p>
        )}
      </section>
    </div>
  );
}
