"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowRight, Braces, Eye, Play, RotateCcw } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import { ResolvedRequestReview } from "@/components/runbooks/ResolvedRequestReview";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { api, ApiError } from "@/lib/api";
import type { JsonScalar, ResolvedRunbookPreview, Runbook, WorkflowInput } from "@/lib/types";
import { initialRunInputValues, parseRunInputValue, validateRunInputs, workflowInputType } from "@/lib/utils";

function errorText(error: unknown): string | null {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return error ? "The request could not be completed" : null;
}

function describedBy(input: WorkflowInput, hasError: boolean) {
  const id = `run-input-${input.name}`;
  return [input.description ? `${id}-description` : null, hasError ? `${id}-error` : null]
    .filter(Boolean)
    .join(" ") || undefined;
}

export function RunbookRunDialog({
  runbook,
  priorInputValues,
  onOpenChange,
}: {
  runbook: Runbook | null;
  priorInputValues?: Record<string, JsonScalar>;
  onOpenChange: (open: boolean) => void;
}) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [values, setValues] = useState<Record<string, JsonScalar>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [confirmed, setConfirmed] = useState(false);
  const [resolvedPreview, setResolvedPreview] = useState<ResolvedRunbookPreview | null>(null);

  useEffect(() => {
    if (runbook) {
      setValues(initialRunInputValues(runbook.plan.inputs, priorInputValues));
      setErrors({});
      setConfirmed(false);
      setResolvedPreview(null);
    }
  }, [runbook, priorInputValues]);

  const normalizedInputs = useMemo(() => {
    if (!runbook) return {};
    return Object.fromEntries(
      runbook.plan.inputs.flatMap((input) => {
        const value = values[input.name];
        if (!input.required && input.default === null && (value === "" || value === null)) return [];
        return [[input.name, value]];
      }),
    );
  }, [runbook, values]);

  const updateValue = (input: WorkflowInput, value: JsonScalar) => {
    setValues((current) => ({ ...current, [input.name]: value }));
    setErrors((current) => {
      const next = { ...current };
      delete next[input.name];
      return next;
    });
    setResolvedPreview(null);
    setConfirmed(false);
  };

  const preview = useMutation({
    mutationFn: async () => {
      if (!runbook) throw new Error("Runbook is unavailable");
      const nextErrors = validateRunInputs(runbook.plan.inputs, values);
      setErrors(nextErrors);
      if (Object.keys(nextErrors).length) throw new Error("Correct the highlighted inputs before reviewing requests");
      return api.resolveRunbookPreview(runbook.id, normalizedInputs);
    },
    onSuccess: (data) => {
      setResolvedPreview(data);
      setConfirmed(false);
      requestAnimationFrame(() => document.getElementById("resolved-request-review")?.focus());
    },
  });

  const execution = useMutation({
    mutationFn: async () => {
      if (!runbook || !resolvedPreview) throw new Error("Review the exact resolved requests before running");
      if ((resolvedPreview.requires_confirmation ?? runbook.requires_confirmation) && !confirmed) {
        throw new Error("Confirm the exact resolved mutation preview before running");
      }
      return api.executeRunbook(runbook.id, {
        inputs: normalizedInputs,
        preview_token: resolvedPreview.preview_token,
      });
    },
    onSuccess: (workflow) => {
      void queryClient.invalidateQueries({ queryKey: ["workflows"] });
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      if (runbook) void queryClient.invalidateQueries({ queryKey: ["runbook-executions", runbook.id] });
      onOpenChange(false);
      router.push(`/workflows/${workflow.id}`);
    },
  });

  const error = errorText(preview.error) ?? errorText(execution.error);
  const confirmationRequired = resolvedPreview?.requires_confirmation ?? runbook?.requires_confirmation ?? false;

  return (
    <Dialog open={Boolean(runbook)} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-4xl">
        <DialogTitle className="flex items-center gap-2"><Play className="size-4 text-violet-300" /> Run {runbook?.name}</DialogTitle>
        <DialogDescription>
          Enter typed values, then inspect the server-resolved requests. Preview does not contact target APIs; execution may send data to every destination shown.
        </DialogDescription>

        {runbook && (
          <form
            className="mt-5 space-y-5"
            onSubmit={(event) => {
              event.preventDefault();
              if (resolvedPreview) execution.mutate();
              else preview.mutate();
            }}
          >
            {runbook.plan.inputs.length ? (
              <fieldset className="space-y-3">
                <legend className="sr-only">Run inputs</legend>
                {runbook.plan.inputs.map((input) => {
                  const id = `run-input-${input.name}`;
                  const value = values[input.name];
                  const type = workflowInputType(input);
                  return (
                    <div key={input.name}>
                      <label htmlFor={id} className="mb-1.5 flex flex-wrap items-center gap-2 text-xs font-medium text-zinc-200">
                        {input.label}
                        <span className="rounded bg-white/[.06] px-1.5 py-0.5 font-mono text-[9px] text-zinc-300">{type}</span>
                        {input.required && <span className="text-[9px] uppercase tracking-wide text-rose-200">Required</span>}
                      </label>
                      {input.description && <p id={`${id}-description`} className="mb-2 text-[10px] leading-4 text-zinc-400">{input.description}</p>}
                      {input.enum?.length ? (
                        <select
                          id={id}
                          value={value === null || value === undefined ? "" : JSON.stringify(value)}
                          onChange={(event) => {
                            const selected = input.enum?.find((candidate) => JSON.stringify(candidate) === event.target.value);
                            updateValue(input, selected ?? "");
                          }}
                          aria-invalid={Boolean(errors[input.name])}
                          aria-describedby={describedBy(input, Boolean(errors[input.name]))}
                          className="flex h-10 w-full rounded-lg border border-white/10 bg-white/[.035] px-3 py-2 text-sm text-zinc-100 outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70"
                        >
                          <option value="">Choose a value</option>
                          {input.enum.map((candidate) => <option key={JSON.stringify(candidate)} value={JSON.stringify(candidate)}>{String(candidate)}</option>)}
                        </select>
                      ) : type === "boolean" ? (
                        <select
                          id={id}
                          value={typeof value === "boolean" ? String(value) : ""}
                          onChange={(event) => updateValue(input, event.target.value === "" ? "" : event.target.value === "true")}
                          aria-invalid={Boolean(errors[input.name])}
                          aria-describedby={describedBy(input, Boolean(errors[input.name]))}
                          className="flex h-10 w-full rounded-lg border border-white/10 bg-white/[.035] px-3 py-2 text-sm text-zinc-100 outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70"
                        >
                          <option value="">Choose true or false</option>
                          <option value="true">True</option>
                          <option value="false">False</option>
                        </select>
                      ) : (
                        <Input
                          id={id}
                          type={type === "integer" || type === "number" ? "number" : input.format === "email" ? "email" : input.format === "date" ? "date" : input.format === "date-time" ? "datetime-local" : input.format === "uri" ? "url" : "text"}
                          step={type === "integer" ? 1 : type === "number" ? "any" : undefined}
                          min={input.minimum ?? undefined}
                          max={input.maximum ?? undefined}
                          minLength={input.min_length ?? undefined}
                          maxLength={input.max_length ?? undefined}
                          pattern={input.pattern ?? undefined}
                          value={value === null || value === undefined ? "" : String(value)}
                          onChange={(event) => updateValue(input, parseRunInputValue(input, event.target.value))}
                          aria-invalid={Boolean(errors[input.name])}
                          aria-describedby={describedBy(input, Boolean(errors[input.name]))}
                          placeholder={input.default === null ? `Enter ${input.label.toLocaleLowerCase()}` : undefined}
                        />
                      )}
                      {errors[input.name] && <p id={`${id}-error`} role="alert" className="mt-1.5 text-[10px] text-rose-200">{errors[input.name]}</p>}
                    </div>
                  );
                })}
              </fieldset>
            ) : (
              <div className="flex items-center gap-3 rounded-xl border border-white/[.09] bg-white/[.025] p-4 text-xs text-zinc-300">
                <Braces className="size-4 text-violet-300" /> This runbook has no run-time inputs.
              </div>
            )}

            {resolvedPreview && (
              <div id="resolved-request-review" tabIndex={-1} className="scroll-mt-6 outline-none">
                <ResolvedRequestReview preview={resolvedPreview} />
              </div>
            )}

            {resolvedPreview && confirmationRequired && (
              <label className="flex cursor-pointer items-start gap-3 rounded-xl border-amber-300/35 bg-amber-300/[.09] p-4">
                <input
                  type="checkbox"
                  checked={confirmed}
                  onChange={(event) => setConfirmed(event.target.checked)}
                  className="mt-0.5 size-4 accent-amber-300"
                />
                <span>
                  <span className="flex items-center gap-2 text-xs font-semibold text-amber-100">
                    <AlertTriangle className="size-3.5" /> Confirm this exact resolved mutation preview
                  </span>
                  <span className="mt-1 block text-[10px] leading-5 text-amber-50/80">
                    I approve steps {runbook.mutating_steps.join(", ")} for plan revision {resolvedPreview.plan_revision}. Changing an input, plan, destination, or connection invalidates this approval.
                  </span>
                </span>
              </label>
            )}

            {error && <div role="alert" className="rounded-lg border border-rose-300/25 bg-rose-300/[.08] px-3 py-2 text-xs text-rose-100">{error}</div>}

            <div className="flex flex-wrap justify-end gap-2 border-t border-white/[.08] pt-4">
              <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Close</Button>
              {resolvedPreview && <Button type="button" variant="outline" onClick={() => preview.mutate()} disabled={preview.isPending}><RotateCcw className="size-3.5" /> Resolve again</Button>}
              <Button
                type="submit"
                variant="primary"
                disabled={preview.isPending || execution.isPending || (Boolean(resolvedPreview) && confirmationRequired && !confirmed)}
              >
                {preview.isPending ? <><span className="size-3.5 animate-spin rounded-full border-2 border-white/25 border-t-white" /> Resolving requests</> : execution.isPending ? <><span className="size-3.5 animate-spin rounded-full border-2 border-white/25 border-t-white" /> Starting run</> : resolvedPreview ? <>Run reviewed requests <ArrowRight className="size-3.5" /></> : <><Eye className="size-3.5" /> Review exact requests</>}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
