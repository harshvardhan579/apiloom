"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import { AlertTriangle, ArrowLeft, Braces, Clock3, Copy, GitBranch, RotateCcw, Square, Trash2, Workflow as WorkflowIcon } from "lucide-react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { WorkflowGraph } from "@/components/graph/WorkflowGraph";
import { AuditTerminal } from "@/components/inspector/AuditTerminal";
import { StepInspector } from "@/components/inspector/StepInspector";
import { RunbookRunDialog } from "@/components/runbooks/RunbookRunDialog";
import { StatusBadge } from "@/components/status-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { OutcomeCard } from "@/components/workflows/OutcomeCard";
import { api } from "@/lib/api";
import { useStudioStore } from "@/lib/store";
import { countStepRetries, shortId } from "@/lib/utils";

function durationLabel(createdAt: string, updatedAt: string) {
  const milliseconds = Math.max(0, new Date(updatedAt).getTime() - new Date(createdAt).getTime());
  return milliseconds < 1_000 ? `${milliseconds}ms` : `${(milliseconds / 1_000).toFixed(2)}s`;
}

export default function WorkflowDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const queryClient = useQueryClient();
  const selectedStepId = useStudioStore((state) => state.selectedStepId);
  const selectStep = useStudioStore((state) => state.selectStep);
  const [runAgainOpen, setRunAgainOpen] = useState(false);
  const [currentTime, setCurrentTime] = useState(() => Date.now());
  const workflow = useQuery({
    queryKey: ["workflow", id],
    queryFn: () => api.getWorkflow(id),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "PENDING" || status === "RUNNING" || status === "CANCELLING" ? 1_000 : false;
    },
  });
  const logs = useQuery({
    queryKey: ["workflow-logs", id],
    queryFn: () => api.getWorkflowLogs(id),
    refetchInterval: workflow.data?.status === "PENDING" || workflow.data?.status === "RUNNING" || workflow.data?.status === "CANCELLING" ? 1_000 : false,
  });
  const refetchLogs = logs.refetch;
  const runbookId = workflow.data?.runbook_context?.runbook_id;
  const runbook = useQuery({
    queryKey: ["runbook", runbookId],
    queryFn: () => api.getRunbook(runbookId as string),
    enabled: Boolean(runbookId),
  });
  const cancel = useMutation({
    mutationFn: () => api.cancelWorkflow(id),
    onSuccess: (next) => {
      queryClient.setQueryData(["workflow", id], next);
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api.deleteWorkflow(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
      router.push("/");
    },
  });

  useEffect(() => {
    const status = workflow.data?.status;
    if (status && !["PENDING", "RUNNING", "CANCELLING"].includes(status)) {
      void refetchLogs();
    }
  }, [workflow.data?.status, refetchLogs]); // A terminal transition needs one final audit snapshot.

  useEffect(() => {
    const timer = window.setInterval(() => setCurrentTime(Date.now()), 1_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    selectStep(null);
  }, [id, selectStep]);

  const selectedStep = useMemo(
    () => workflow.data?.steps.find((step) => step.id === selectedStepId) ?? null,
    [workflow.data?.steps, selectedStepId],
  );
  const retryCount = workflow.data?.steps.reduce(
    (total, step) => total + countStepRetries(step.id, logs.data ?? []),
    0,
  ) ?? 0;

  if (workflow.isLoading) {
    return (
      <div className="mx-auto max-w-[1480px] px-5 py-8 sm:px-7">
        <div className="h-20 animate-pulse rounded-xl bg-white/[.025]" />
        <div className="mt-5 h-[520px] animate-pulse rounded-2xl bg-white/[.025]" />
      </div>
    );
  }

  if (workflow.isError || !workflow.data) {
    return (
      <div className="grid min-h-[calc(100vh-4rem)] place-items-center px-5">
        <div className="text-center">
          <div className="mx-auto grid size-12 place-items-center rounded-xl border border-rose-400/15 bg-rose-400/[.05]">
            <WorkflowIcon className="size-5 text-rose-300" />
          </div>
          <h1 className="mt-4 text-lg font-semibold text-zinc-200">Workflow unavailable</h1>
          <p className="mt-2 text-sm text-zinc-600">The execution could not be loaded from APILoom.</p>
          <Button asChild variant="outline" className="mt-5"><Link href="/">Return to studio</Link></Button>
        </div>
      </div>
    );
  }

  const data = workflow.data;
  const active = ["PENDING", "RUNNING", "CANCELLING"].includes(data.status);
  const lastProgressAt = data.last_heartbeat_at ?? data.updated_at;
  const progressAgeSeconds = Math.max(0, Math.floor((currentTime - new Date(lastProgressAt).getTime()) / 1_000));
  const appearsStuck = active && progressAgeSeconds >= 30;

  return (
    <div className="mx-auto max-w-[1480px] px-4 pb-10 pt-6 sm:px-7">
      <motion.div initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} className="mb-5">
        <div className="flex flex-wrap items-center gap-2 text-xs text-zinc-600">
          <Link href="/" className="flex items-center gap-1.5 transition hover:text-zinc-300">
            <ArrowLeft className="size-3.5" /> Studio
          </Link>
          <span>/</span>
          <span className="font-mono">workflows</span>
          <span>/</span>
          <span className="font-mono text-zinc-400">{shortId(data.id)}</span>
        </div>

        <div className="mt-4 flex flex-col gap-4 lg:flex-row lg:items-start">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={data.status} />
              <Badge>#{shortId(data.id)}</Badge>
              <button
                onClick={() => navigator.clipboard.writeText(data.id)}
                className="rounded p-1 text-zinc-700 transition hover:bg-white/5 hover:text-zinc-400"
                aria-label="Copy workflow ID"
              >
                <Copy className="size-3" />
              </button>
            </div>
            <h1 className="mt-3 line-clamp-3 max-w-4xl text-balance text-xl font-semibold leading-7 tracking-[-.025em] text-zinc-100 sm:text-2xl">
              {data.user_prompt}
            </h1>
            {data.runbook_context && (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-zinc-500">
                <span>Run from</span>
                <Link href={`/runbooks/${data.runbook_context.runbook_id}`} className="font-medium text-violet-300 transition hover:text-violet-200">{data.runbook_context.runbook_name}</Link>
                <Button variant="ghost" size="sm" className="h-7" onClick={() => setRunAgainOpen(true)} disabled={!runbook.data}><RotateCcw className="size-3" /> Run again</Button>
              </div>
            )}
            <div className="mt-3 flex flex-wrap gap-2">
              {active && (
                <Button variant="danger" size="sm" onClick={() => cancel.mutate()} disabled={cancel.isPending || data.status === "CANCELLING"}>
                  <Square className="size-3" /> {data.status === "CANCELLING" || cancel.isPending ? "Cancellation requested" : "Cancel run"}
                </Button>
              )}
              {!active && (
                <Button variant="ghost" size="sm" onClick={() => { if (window.confirm("Delete this workflow, its step outputs, and audit history? This cannot be undone.")) remove.mutate(); }} disabled={remove.isPending}>
                  <Trash2 className="size-3" /> {remove.isPending ? "Deleting" : "Delete history"}
                </Button>
              )}
            </div>
            {(cancel.isError || remove.isError) && <p role="alert" className="mt-2 text-xs text-rose-200">{cancel.error?.message ?? remove.error?.message ?? "The lifecycle request failed"}</p>}
          </div>
          <div className="grid shrink-0 grid-cols-3 gap-px overflow-hidden rounded-xl border border-white/[.07] bg-white/[.07]">
            {[
              { label: "Steps", value: data.steps.length, icon: GitBranch },
              { label: "Retries", value: retryCount, icon: RotateCcw },
              { label: "Duration", value: durationLabel(data.created_at, data.updated_at), icon: Clock3 },
            ].map((metric) => {
              const Icon = metric.icon;
              return (
                <div key={metric.label} className="min-w-[92px] bg-[#0b0d13] px-3 py-2.5">
                  <div className="flex items-center gap-1.5 font-mono text-[8px] uppercase tracking-[.1em] text-zinc-600">
                    <Icon className="size-3" /> {metric.label}
                  </div>
                  <div className="mt-1 text-sm font-medium text-zinc-300">{metric.value}</div>
                </div>
              );
            })}
          </div>
        </div>
      </motion.div>

      {appearsStuck && (
        <div role="status" className="mb-4 flex items-start gap-3 rounded-xl border border-amber-300/30 bg-amber-300/[.08] p-4 text-amber-50">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <div><div className="text-xs font-semibold">No recorded progress for {progressAgeSeconds} seconds</div><p className="mt-1 text-[10px] leading-5 text-amber-50/75">The request may still be waiting on its bounded timeout. You can request cancellation; APILoom checks cancellation between steps, requests, and retry waits.</p></div>
        </div>
      )}

      <div className="space-y-4">
        <OutcomeCard status={data.status} result={data.result} workflowId={data.id} />
        <Card className="overflow-hidden">
          <CardHeader className="flex-row items-center justify-between space-y-0 border-b border-white/[.06] px-4 py-3">
            <div>
              <CardTitle className="flex items-center gap-2"><GitBranch className="size-4 text-violet-300" /> Workflow graph</CardTitle>
            </div>
            <div className="flex items-center gap-2 font-mono text-[9px] text-zinc-600">
              <Braces className="size-3" /> Select a node or focus it and press Enter to inspect
            </div>
          </CardHeader>
          <CardContent className="p-0">
            <WorkflowGraph
              steps={data.steps}
              logs={logs.data ?? []}
              status={data.status}
              selectedStepId={selectedStepId}
              onSelectStep={(step) => selectStep(step.id)}
            />
          </CardContent>
        </Card>

        <AuditTerminal workflowId={id} status={data.status} />
      </div>

      <StepInspector step={selectedStep} logs={logs.data ?? []} onClose={() => selectStep(null)} />
      <RunbookRunDialog
        runbook={runAgainOpen ? runbook.data ?? null : null}
        priorInputValues={data.runbook_context?.input_values}
        onOpenChange={setRunAgainOpen}
      />
    </div>
  );
}
