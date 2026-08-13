import { Cable, Globe2 } from "lucide-react";
import type { Connection, WorkflowPlan } from "@/lib/types";
import { matchingConnections, planOrigins } from "@/lib/utils";

export function ConnectionSelector({
  plan,
  connections,
  selectedIds,
  onChange,
  loading = false,
}: {
  plan: WorkflowPlan;
  connections: Connection[];
  selectedIds: string[];
  onChange: (ids: string[]) => void;
  loading?: boolean;
}) {
  const origins = planOrigins(plan);
  const matching = matchingConnections(plan, connections);

  return (
    <section className="mt-5 border-t border-white/[.06] pt-5" aria-labelledby="connection-selector-title">
      <div className="flex items-center gap-2">
        <Cable className="size-3.5 text-cyan-300" />
        <h4 id="connection-selector-title" className="text-xs font-medium text-zinc-300">API connections</h4>
      </div>
      <p className="mt-1.5 text-[10px] leading-4 text-zinc-600">Optional credentials are injected only when a request exactly matches the connection&apos;s origin.</p>
      {loading ? (
        <div className="mt-3 h-14 animate-pulse rounded-lg bg-white/[.025]" />
      ) : matching.length ? (
        <div className="mt-3 space-y-2">
          {matching.map((connection) => (
            <label key={connection.id} className="flex cursor-pointer items-start gap-2.5 rounded-lg border border-white/[.07] bg-white/[.02] p-3">
              <input
                type="checkbox"
                checked={selectedIds.includes(connection.id)}
                onChange={(event) => onChange(event.target.checked ? [...selectedIds, connection.id] : selectedIds.filter((id) => id !== connection.id))}
                className="mt-0.5 size-4 accent-violet-500"
              />
              <span className="min-w-0">
                <span className="block text-xs font-medium text-zinc-300">{connection.name}</span>
                <span className="mt-1 flex items-center gap-1 truncate font-mono text-[9px] text-zinc-600"><Globe2 className="size-2.5" /> {connection.allowed_origin}</span>
              </span>
            </label>
          ))}
        </div>
      ) : (
        <p className="mt-3 rounded-lg border border-dashed border-white/[.08] px-3 py-3 text-[10px] leading-4 text-zinc-600">
          No saved connection exactly matches {origins.join(", ") || "this plan"}. You can save and run without credentials.
        </p>
      )}
    </section>
  );
}
