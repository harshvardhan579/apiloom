"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Cable, Clock3, Download, Edit3, ExternalLink, History, Play, RotateCcw, Star } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { MethodBadge } from "@/components/runbooks/MethodBadge";
import { PlanPreview } from "@/components/runbooks/PlanPreview";
import { RunbookEditDialog } from "@/components/runbooks/RunbookEditDialog";
import { RunbookRunDialog } from "@/components/runbooks/RunbookRunDialog";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { api, ApiError } from "@/lib/api";
import type { JsonScalar, RunbookUpdate } from "@/lib/types";
import { derivePlanRisk, downloadJson, relativeTime, resultSummary, sanitizedRunbookFilename } from "@/lib/utils";

function errorText(error: unknown, fallback: string) {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return fallback;
}

function durationLabel(milliseconds: number | null) {
  if (milliseconds === null) return "In progress";
  return milliseconds < 1_000 ? `${milliseconds}ms` : `${(milliseconds / 1_000).toFixed(2)}s`;
}

export default function RunbookDetailPage() {
  const { id } = useParams<{ id: string }>();
  const queryClient = useQueryClient();
  const [runOpen, setRunOpen] = useState(false);
  const [replayValues, setReplayValues] = useState<Record<string, JsonScalar> | undefined>();
  const [editOpen, setEditOpen] = useState(false);

  const runbook = useQuery({ queryKey: ["runbook", id], queryFn: () => api.getRunbook(id) });
  const history = useQuery({ queryKey: ["runbook-executions", id], queryFn: () => api.listRunbookExecutions(id) });
  const update = useMutation({
    mutationFn: (body: RunbookUpdate) => api.updateRunbook(id, body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["runbook", id] });
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      setEditOpen(false);
    },
  });
  const exportDefinition = useMutation({
    mutationFn: () => api.exportRunbook(id),
    onSuccess: (definition) => downloadJson(definition, sanitizedRunbookFilename(definition.name)),
  });

  if (runbook.isLoading) return <div className="mx-auto max-w-6xl px-5 py-10"><div className="h-44 animate-pulse rounded-2xl bg-white/[.025]" /><div className="mt-5 h-[520px] animate-pulse rounded-2xl bg-white/[.025]" /></div>;
  if (runbook.isError || !runbook.data) return (
    <div className="grid min-h-[calc(100vh-4rem)] place-items-center px-5 text-center">
      <div><h1 className="text-lg font-semibold text-zinc-200">Runbook unavailable</h1><p className="mt-2 text-sm text-zinc-600">{errorText(runbook.error, "The saved definition could not be loaded.")}</p><Button asChild variant="outline" className="mt-5"><Link href="/">Return to My Runbooks</Link></Button></div>
    </div>
  );

  const data = runbook.data;
  const risk = derivePlanRisk(data.plan);
  const openRun = (inputs?: Record<string, JsonScalar>) => {
    setReplayValues(inputs ? { ...inputs } : undefined);
    setRunOpen(true);
  };

  return (
    <div className="mx-auto max-w-6xl px-4 pb-14 pt-7 sm:px-7">
      <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-600">
        <Link href="/" className="flex items-center gap-1.5 transition hover:text-zinc-300"><ArrowLeft className="size-3.5" /> My Runbooks</Link><span>/</span><span className="truncate text-zinc-400">{data.name}</span>
      </div>

      <header className="mt-5 rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-5 sm:p-6">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="violet">Saved runbook</Badge>
              {data.is_favorite && <Badge className="border-amber-400/15 bg-amber-400/[.06] text-amber-300"><Star className="mr-1 size-2.5 fill-current" /> Favorite</Badge>}
              {data.methods.map((method) => <MethodBadge key={method} method={method} />)}
            </div>
            <h1 className="mt-3 text-2xl font-semibold tracking-[-.03em] text-zinc-100 sm:text-3xl">{data.name}</h1>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-zinc-500">{data.description || "No description yet."}</p>
            <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-[10px] text-zinc-600">
              <span>{data.step_count} steps</span><span>{data.input_count} inputs</span><span>{data.domains.join(", ")}</span><span>{data.connections?.length ?? 0} connections</span>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={() => openRun()}><Play className="size-3.5" /> Run</Button>
            <Button variant="outline" onClick={() => { update.reset(); setEditOpen(true); }}><Edit3 className="size-3.5" /> Edit</Button>
            <Button variant="ghost" aria-pressed={data.is_favorite} onClick={() => update.mutate({ is_favorite: !data.is_favorite })}><Star className={data.is_favorite ? "size-3.5 fill-current text-amber-300" : "size-3.5"} /> {data.is_favorite ? "Favorited" : "Favorite"}</Button>
            <Button variant="ghost" onClick={() => exportDefinition.mutate()} disabled={exportDefinition.isPending}><Download className="size-3.5" /> {exportDefinition.isPending ? "Preparing…" : "Connection-free export"}</Button>
          </div>
        </div>
        <p className="mt-4 text-[10px] leading-5 text-amber-100/75">Connection-free exports omit bound credentials, runtime inputs, execution outputs, and audit logs. Source prompts and literal plan values remain and may contain sensitive text; inspect the file before sharing it.</p>
        {exportDefinition.isError && <div role="alert" className="mt-4 text-xs text-rose-300">{errorText(exportDefinition.error, "Unable to download the connection-free definition")}</div>}
      </header>

      <div className="mt-5 grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_300px]">
        <section className="min-w-0 rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-4 sm:p-5">
          <h2 className="mb-4 text-sm font-semibold text-zinc-100">Reviewed definition</h2>
          <PlanPreview plan={data.plan} risk={risk} />
        </section>
        <aside className="h-fit min-w-0 space-y-4 lg:sticky lg:top-24">
          <section className="min-w-0 rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-5">
            <div className="flex items-center gap-2"><Cable className="size-4 text-cyan-300" /><h2 className="text-sm font-semibold text-zinc-100">Bound connections</h2></div>
            <p className="mt-1.5 text-[10px] leading-4 text-zinc-600">Credentials apply only to exact matching origins.</p>
            {(data.connections?.length ?? 0) ? <ul className="mt-4 min-w-0 space-y-2">{data.connections?.map((connection) => <li key={connection.id} className="min-w-0 rounded-lg border border-white/[.06] bg-white/[.02] p-3"><div className="break-words text-xs font-medium text-zinc-300">{connection.name}</div><div className="mt-1 truncate font-mono text-[9px] text-zinc-600">{connection.allowed_origin}</div><div className="mt-1 text-[9px] text-zinc-700">{connection.auth_type === "BEARER" ? "Bearer token" : connection.header_name}</div></li>)}</ul> : <p className="mt-4 rounded-lg border border-dashed border-white/[.08] p-3 text-[10px] leading-4 text-zinc-600">No credentials bound. Public requests still work.</p>}
          </section>
        </aside>
      </div>

      <section className="mt-5 rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-4 sm:p-5" aria-labelledby="execution-history-heading">
        <div className="flex items-center gap-2"><History className="size-4 text-violet-300" /><h2 id="execution-history-heading" className="text-sm font-semibold text-zinc-100">Execution history</h2><span className="ml-auto text-[10px] text-zinc-600">Newest first</span></div>
        {history.isLoading && <div className="mt-4 space-y-2">{Array.from({ length: 3 }).map((_, index) => <div key={index} className="h-20 animate-pulse rounded-xl bg-white/[.025]" />)}</div>}
        {history.isError && <div role="alert" className="mt-4 text-xs text-rose-300">{errorText(history.error, "Unable to load execution history")}</div>}
        {history.data?.length === 0 && <div className="mt-4 rounded-xl border border-dashed border-white/[.08] p-8 text-center"><Clock3 className="mx-auto size-4 text-zinc-700" /><p className="mt-2 text-xs text-zinc-600">This runbook has not been run yet.</p></div>}
        {(history.data?.length ?? 0) > 0 && (
          <div className="mt-4 space-y-2">
            {history.data?.map((execution) => (
              <article key={execution.workflow_id} className="rounded-xl border border-white/[.065] bg-black/15 p-3.5">
                <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
                  <div className="flex min-w-0 flex-1 items-start gap-3">
                    <StatusBadge status={execution.status} compact />
                    <div className="min-w-0"><div className="truncate text-xs text-zinc-300">{resultSummary(execution.result)}</div><div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 font-mono text-[9px] text-zinc-600"><span>{relativeTime(execution.created_at)}</span><span>{durationLabel(execution.duration_ms)}</span><span>{execution.step_count} steps</span></div></div>
                  </div>
                  <div className="max-w-full overflow-x-auto rounded-lg bg-white/[.025] px-3 py-2 font-mono text-[9px] text-zinc-500 sm:max-w-[260px]">{JSON.stringify(execution.input_values)}</div>
                  <div className="flex gap-2">
                    <Button asChild variant="ghost" size="sm"><Link href={`/workflows/${execution.workflow_id}`}>Open <ExternalLink className="size-3" /></Link></Button>
                    <Button variant="outline" size="sm" onClick={() => openRun(execution.input_values)}><RotateCcw className="size-3" /> Run again</Button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <RunbookRunDialog runbook={runOpen ? data : null} priorInputValues={replayValues} onOpenChange={(open) => { setRunOpen(open); if (!open) setReplayValues(undefined); }} />
      <RunbookEditDialog runbook={editOpen ? data : null} pending={update.isPending} error={update.isError ? errorText(update.error, "Unable to update runbook") : null} onOpenChange={setEditOpen} onSave={(_, body) => update.mutate(body)} />
    </div>
  );
}
