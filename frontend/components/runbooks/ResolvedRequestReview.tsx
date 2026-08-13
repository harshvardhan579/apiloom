import {
  AlertOctagon,
  AlertTriangle,
  Cable,
  ChevronDown,
  Eye,
  Globe2,
  KeyRound,
  RotateCcw,
  ShieldCheck,
} from "lucide-react";
import { MethodBadge } from "@/components/runbooks/MethodBadge";
import type { ResolvedRunbookPreview } from "@/lib/types";

function JsonBlock({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <div className="mb-1.5 font-mono text-[9px] uppercase tracking-[.12em] text-zinc-400">{label}</div>
      <pre className="max-h-56 overflow-auto whitespace-pre-wrap break-all rounded-lg border border-white/10 bg-black/30 p-3 font-mono text-[10px] leading-5 text-zinc-300">
        {JSON.stringify(value, null, 2)}
      </pre>
    </div>
  );
}

export function ResolvedRequestReview({ preview }: { preview: ResolvedRunbookPreview }) {
  const crossOrigin = Boolean(preview.cross_origin_flows?.length) || preview.steps.some((step) => (step.cross_origin_sources?.length ?? 0) > 0);

  return (
    <section aria-labelledby="resolved-review-title" className="space-y-3">
      <div className="rounded-xl border border-violet-400/25 bg-violet-400/[.07] p-4">
        <div className="flex items-start gap-3">
          <Eye className="mt-0.5 size-4 shrink-0 text-violet-200" />
          <div>
            <h3 id="resolved-review-title" className="text-xs font-semibold text-zinc-100">Exact outgoing request review</h3>
            <p className="mt-1 text-[10px] leading-5 text-zinc-300">
              These requests were resolved without contacting target APIs. Connection credentials are injected only at execution and appear as masked values here.
            </p>
          </div>
        </div>
      </div>

      {crossOrigin && (
        <div role="alert" className="rounded-xl border-rose-400/35 bg-rose-400/[.09] p-4 text-rose-100">
          <div className="flex items-start gap-3">
            <AlertOctagon className="mt-0.5 size-4 shrink-0" />
            <div>
              <div className="text-xs font-semibold">Cross-origin data transfer</div>
              <p className="mt-1 text-[10px] leading-5 text-rose-100/80">A prior response or input from one origin will be sent to a different destination. Review each source below before approving.</p>
            </div>
          </div>
        </div>
      )}

      {(preview.warnings ?? []).map((warning) => (
        <div key={warning} role="alert" className="flex items-start gap-2 rounded-lg border border-amber-400/25 bg-amber-400/[.07] p-3 text-[10px] leading-5 text-amber-100">
          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" /> {warning}
        </div>
      ))}

      <ol className="space-y-3">
        {preview.steps.map((step) => {
          const flows = preview.cross_origin_flows?.filter((flow) => flow.to_step === step.step_order) ?? [];
          const retryEnabled = step.retry_policy.enabled ?? (step.retry_policy.safe_method ? step.retry_policy.max_attempts > 1 : Boolean(step.retry_policy.allow_mutation_retry && step.retry_policy.declared_idempotent));
          const destinationAllowed = step.destination?.allowed ?? true;
          const administratorException = step.destination?.administrator_exception ?? step.administrator_private_exception ?? false;
          return (
          <li key={step.step_order} className="rounded-xl border border-white/10 bg-black/20 p-4">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[10px] text-zinc-400">Step {step.step_order}</span>
              <MethodBadge method={step.method} />
              <span className="text-xs font-medium text-zinc-100">{step.description ?? `Request step ${step.step_order}`}</span>
            </div>

            <dl className="mt-3 grid gap-2 text-[10px] sm:grid-cols-2">
              <div className="rounded-lg border border-white/[.07] bg-white/[.025] p-3">
                <dt className="flex items-center gap-1.5 text-zinc-400"><Globe2 className="size-3" /> Exact destination origin</dt>
                <dd className="mt-1 break-all font-mono text-zinc-200">{step.origin}</dd>
              </div>
              <div className="rounded-lg border border-white/[.07] bg-white/[.025] p-3">
                <dt className="flex items-center gap-1.5 text-zinc-400"><ShieldCheck className="size-3" /> Destination policy</dt>
                <dd className={destinationAllowed ? "mt-1 text-emerald-200" : "mt-1 text-rose-200"}>
                  {destinationAllowed ? "Allowed" : "Blocked"}
                  {administratorException ? " · administrator private-origin exception" : ""}
                  {step.destination?.reason ? ` · ${step.destination.reason}` : ""}
                </dd>
              </div>
              <div className="rounded-lg border border-white/[.07] bg-white/[.025] p-3">
                <dt className="flex items-center gap-1.5 text-zinc-400"><Cable className="size-3" /> Connection</dt>
                <dd className="mt-1 text-zinc-200">{step.connection ? `${step.connection.name} · ${step.connection.origin}` : "No connection credentials"}</dd>
              </div>
              <div className="rounded-lg border border-white/[.07] bg-white/[.025] p-3">
                <dt className="flex items-center gap-1.5 text-zinc-400"><RotateCcw className="size-3" /> Retry policy</dt>
                <dd className="mt-1 text-zinc-200">
                  {retryEnabled ? `Up to ${step.retry_policy.max_attempts} attempts` : "No automatic retry"}
                  {step.retry_policy.idempotency_strategy ? ` · ${step.retry_policy.idempotency_strategy}` : ""}
                  {step.retry_policy.explanation ? ` · ${step.retry_policy.explanation}` : ""}
                </dd>
              </div>
            </dl>

            <div className="mt-3 space-y-3">
              <div>
                <div className="font-mono text-[9px] uppercase tracking-[.12em] text-zinc-400">URL template</div>
                <code className="mt-1.5 block overflow-x-auto rounded-lg border border-white/[.07] bg-black/30 p-3 text-[10px] text-zinc-300">{step.template_url}</code>
              </div>
              <div>
                <div className="font-mono text-[9px] uppercase tracking-[.12em] text-zinc-400">Fully resolved URL</div>
                <code className="mt-1.5 block overflow-x-auto rounded-lg border border-cyan-400/15 bg-cyan-400/[.04] p-3 text-[10px] text-cyan-100">{step.resolved_url}</code>
              </div>
              <div className="grid min-w-0 gap-3 sm:grid-cols-2">
                <JsonBlock label="Query parameters" value={step.query} />
                <JsonBlock label="Headers (credentials masked)" value={step.headers} />
              </div>
              <JsonBlock label="Full request payload" value={step.payload} />
            </div>

            <details className="group mt-3 rounded-lg border border-white/[.07] bg-white/[.02] p-3">
              <summary className="flex cursor-pointer list-none items-center gap-2 text-[10px] font-medium text-zinc-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300">
                <ChevronDown className="size-3 transition group-open:rotate-180" /> Value sources, assertions, and data flow
              </summary>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <JsonBlock label="Interpolated value sources" value={step.value_sources} />
                <JsonBlock label="Assertions" value={step.assertions} />
              </div>
              {(flows.length > 0 || (step.cross_origin_sources?.length ?? 0) > 0) && (
                <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-400/25 bg-rose-400/[.06] p-3 text-[10px] leading-5 text-rose-100">
                  <KeyRound className="mt-0.5 size-3.5 shrink-0" /> Data crossing into {step.origin}: {flows.map((flow) => `${flow.from_origin} (step ${flow.from_step})`).join(", ") || step.cross_origin_sources?.join(", ")}
                </div>
              )}
            </details>
          </li>
        );})}
      </ol>
    </section>
  );
}
