"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "framer-motion";
import {
  AlertCircle,
  BookOpen,
  Braces,
  Library,
  Plus,
  Search,
  Sparkles,
  Star,
} from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { PlanPreview } from "@/components/runbooks/PlanPreview";
import { ConnectionSelector } from "@/components/connections/ConnectionSelector";
import { RunbookCard } from "@/components/runbooks/RunbookCard";
import { RunbookEditDialog } from "@/components/runbooks/RunbookEditDialog";
import { RunbookRunDialog } from "@/components/runbooks/RunbookRunDialog";
import { PromptInput } from "@/components/playground/PromptInput";
import { TemplateCards, type WorkflowTemplate } from "@/components/playground/TemplateCards";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";
import { useStudioStore } from "@/lib/store";
import type { Runbook, RunbookPreview, RunbookUpdate } from "@/lib/types";
import { filterRunbooks } from "@/lib/utils";

type HomeTab = "library" | "create";

function errorMessage(error: unknown, fallback: string) {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return fallback;
}

export default function StudioPage() {
  const queryClient = useQueryClient();
  const setPrompt = useStudioStore((state) => state.setPromptDraft);
  const [activeTab, setActiveTab] = useState<HomeTab>("library");
  const [preview, setPreview] = useState<RunbookPreview | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [search, setSearch] = useState("");
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [runTarget, setRunTarget] = useState<Runbook | null>(null);
  const [editTarget, setEditTarget] = useState<Runbook | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [connectionIds, setConnectionIds] = useState<string[]>([]);

  useEffect(() => {
    const activateHash = () => {
      if (window.location.hash === "#create") setActiveTab("create");
    };
    activateHash();
    window.addEventListener("hashchange", activateHash);
    return () => window.removeEventListener("hashchange", activateHash);
  }, []);

  const runbooks = useQuery({ queryKey: ["runbooks"], queryFn: api.listRunbooks });
  const connections = useQuery({
    queryKey: ["connections"],
    queryFn: api.listConnections,
    enabled: Boolean(preview),
  });
  const visibleRunbooks = useMemo(
    () => filterRunbooks(runbooks.data ?? [], search, favoritesOnly),
    [favoritesOnly, runbooks.data, search],
  );

  const previewMutation = useMutation({
    mutationFn: api.previewRunbook,
    onSuccess: (data) => {
      setPreview(data);
      setConnectionIds([]);
      setName((current) => current || (data.plan.steps[0]?.description ?? "API runbook").slice(0, 120));
      setNotice(null);
      requestAnimationFrame(() => document.getElementById("plan-preview")?.scrollIntoView({ behavior: "smooth", block: "start" }));
    },
  });

  const createMutation = useMutation({
    mutationFn: api.createRunbook,
    onSuccess: (created) => {
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      setNotice(`Saved “${created.name}”. It is ready to run with new inputs.`);
      setPreview(null);
      setName("");
      setDescription("");
      setPrompt("");
      setConnectionIds([]);
      setActiveTab("library");
      window.history.replaceState(null, "", window.location.pathname);
    },
  });

  const favoriteMutation = useMutation({
    mutationFn: ({ runbook }: { runbook: Runbook }) => api.updateRunbook(runbook.id, { is_favorite: !runbook.is_favorite }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["runbooks"] }),
  });

  const editMutation = useMutation({
    mutationFn: ({ id, update }: { id: string; update: RunbookUpdate }) => api.updateRunbook(id, update),
    onSuccess: (updated) => {
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      setNotice(`Updated “${updated.name}”.`);
      setEditTarget(null);
    },
  });

  const deleteMutation = useMutation({
    mutationFn: api.deleteRunbook,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      setNotice("Runbook removed. Historical workflow executions are retained.");
    },
  });

  const selectTemplate = (template: WorkflowTemplate) => {
    setPrompt(template.prompt);
    setPreview(null);
    document.getElementById("prompt-composer")?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  const save = () => {
    if (!preview || !name.trim()) return;
    createMutation.mutate({
      name: name.trim(),
      description: description.trim(),
      source_prompt: preview.source_prompt,
      plan: preview.plan,
      is_favorite: false,
      connection_ids: connectionIds,
    });
  };

  return (
    <div className="relative isolate min-h-[calc(100vh-4rem)] overflow-hidden">
      <div className="pointer-events-none absolute inset-0 -z-10 bg-grid-fade bg-[size:52px_52px] [mask-image:linear-gradient(to_bottom,black,transparent_68%)]" />
      <div className="pointer-events-none absolute left-1/2 top-0 -z-10 h-72 w-[44rem] -translate-x-1/2 rounded-full bg-violet-500/[.075] blur-[100px]" />

      <div className="mx-auto max-w-6xl px-5 pb-16 pt-12 sm:px-8 lg:pt-16">
        <motion.div initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="mb-8">
          <Badge variant="violet" className="mb-4 w-fit gap-2 rounded-full px-3 py-1">
            <span className="size-1.5 rounded-full bg-violet-300 shadow-[0_0_10px_rgba(196,181,253,.8)]" />
            Local-first reusable runbooks
          </Badge>
          <h1 className="max-w-4xl text-balance text-3xl font-semibold tracking-[-.04em] text-zinc-100 sm:text-4xl lg:text-[46px] lg:leading-[1.08]">
            Build an API workflow once.
            <span className="bg-gradient-to-r from-violet-300 via-violet-200 to-cyan-300 bg-clip-text text-transparent"> Run it whenever you need it.</span>
          </h1>
          <p className="mt-4 max-w-2xl text-sm leading-6 text-zinc-500">
            Preview a structured plan, save it to your library, then rerun the exact plan with new inputs—without another planner call.
          </p>
        </motion.div>

        <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as HomeTab)}>
          <TabsList className="h-11 p-1.5" aria-label="Runbook workspace">
            <TabsTrigger value="library" className="h-8 gap-2 px-4">
              <Library className="size-3.5" /> My Runbooks
              {runbooks.data && <span className="rounded bg-white/[.06] px-1.5 font-mono text-[9px]">{runbooks.data.length}</span>}
            </TabsTrigger>
            <TabsTrigger value="create" className="h-8 gap-2 px-4">
              <Sparkles className="size-3.5" /> Create with AI
            </TabsTrigger>
          </TabsList>

          <TabsContent value="library" className="mt-7">
            {notice && (
              <div role="status" className="mb-5 flex items-start gap-2 rounded-xl border border-emerald-400/15 bg-emerald-400/[.045] px-4 py-3 text-xs text-emerald-300">
                <BookOpen className="mt-0.5 size-3.5 shrink-0" /> {notice}
                <button type="button" onClick={() => setNotice(null)} className="ml-auto text-emerald-300/50 hover:text-emerald-200" aria-label="Dismiss notification">×</button>
              </div>
            )}

            <div className="mb-5 flex flex-col gap-3 sm:flex-row sm:items-center">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-zinc-600" />
                <Input
                  value={search}
                  onChange={(event) => setSearch(event.target.value)}
                  placeholder="Search runbook names and descriptions"
                  aria-label="Search runbooks"
                  className="pl-9"
                />
              </div>
              <Button
                type="button"
                variant={favoritesOnly ? "outline" : "ghost"}
                onClick={() => setFavoritesOnly((value) => !value)}
                aria-pressed={favoritesOnly}
                className={favoritesOnly ? "border-amber-400/20 text-amber-300" : ""}
              >
                <Star className={favoritesOnly ? "size-3.5 fill-current" : "size-3.5"} /> Favorites
              </Button>
              <Button type="button" variant="primary" onClick={() => setActiveTab("create")}>
                <Plus className="size-3.5" /> New runbook
              </Button>
            </div>

            {runbooks.isLoading && (
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-label="Loading runbooks">
                {Array.from({ length: 6 }).map((_, index) => <div key={index} className="h-[306px] animate-pulse rounded-2xl border border-white/[.05] bg-white/[.025]" />)}
              </div>
            )}
            {runbooks.isError && (
              <div role="alert" className="rounded-2xl border border-rose-400/15 bg-rose-400/[.045] p-5">
                <div className="flex items-center gap-2 text-sm font-medium text-rose-200"><AlertCircle className="size-4" /> Runbook library unavailable</div>
                <p className="mt-2 text-xs text-rose-200/55">{errorMessage(runbooks.error, "The API could not load your runbooks.")}</p>
                <Button variant="outline" size="sm" className="mt-4" onClick={() => void runbooks.refetch()}>Try again</Button>
              </div>
            )}
            {!runbooks.isLoading && !runbooks.isError && visibleRunbooks.length > 0 && (
              <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                {visibleRunbooks.map((runbook, index) => (
                  <RunbookCard
                    key={runbook.id}
                    runbook={runbook}
                    index={index}
                    favoritePending={favoriteMutation.isPending && favoriteMutation.variables?.runbook.id === runbook.id}
                    onRun={setRunTarget}
                    onEdit={(target) => {
                      editMutation.reset();
                      setEditTarget(target);
                    }}
                    onToggleFavorite={(target) => favoriteMutation.mutate({ runbook: target })}
                    onDelete={(target) => {
                      if (window.confirm(`Delete “${target.name}”? Historical workflow runs will be kept.`)) {
                        deleteMutation.mutate(target.id);
                      }
                    }}
                  />
                ))}
              </div>
            )}
            {!runbooks.isLoading && !runbooks.isError && visibleRunbooks.length === 0 && (
              <div className="rounded-2xl border border-dashed border-white/[.09] bg-white/[.015] px-5 py-16 text-center">
                <div className="mx-auto grid size-12 place-items-center rounded-xl border border-violet-400/15 bg-violet-500/[.06]">
                  {runbooks.data?.length ? <Search className="size-5 text-violet-300" /> : <Braces className="size-5 text-violet-300" />}
                </div>
                <h2 className="mt-4 text-base font-semibold text-zinc-200">
                  {runbooks.data?.length ? "No matching runbooks" : "Build your first reusable runbook"}
                </h2>
                <p className="mx-auto mt-2 max-w-md text-xs leading-5 text-zinc-600">
                  {runbooks.data?.length
                    ? "Adjust your search or favorite filter to see more of the library."
                    : "Describe an API task, review the generated steps and risks, then save it for deterministic reruns."}
                </p>
                {!runbooks.data?.length && <Button variant="primary" className="mt-5" onClick={() => setActiveTab("create")}><Sparkles className="size-3.5" /> Create with AI</Button>}
              </div>
            )}
            {deleteMutation.isError && <div role="alert" className="mt-4 text-xs text-rose-300">{errorMessage(deleteMutation.error, "Unable to delete the runbook")}</div>}
          </TabsContent>

          <TabsContent value="create" className="mt-7">
            <div id="prompt-composer" className="scroll-mt-24">
              <div className="mb-4">
                <h2 className="text-base font-semibold text-zinc-100">Describe the reusable procedure</h2>
                <p className="mt-1.5 text-xs leading-5 text-zinc-600">
                  Use values like {"{{input.post_id}}"} for anything you want to change between runs. Previewing does not send HTTP requests. Never use runbook inputs for API keys or passwords.
                </p>
                <div className="mt-3 rounded-xl border border-cyan-300/20 bg-cyan-300/[.055] p-3 text-[11px] leading-5 text-zinc-200">
                  <strong className="text-cyan-100">Before planning:</strong> your prompt is sent to the configured OpenAI model. Target APIs are not contacted during plan or resolved-request preview. When you execute, target APIs receive the reviewed request; results and audit history are stored locally in Postgres.
                </div>
              </div>
              <PromptInput
                onSubmit={(value) => {
                  setPreview(null);
                  previewMutation.mutate(value);
                }}
                isPending={previewMutation.isPending}
                error={previewMutation.isError ? errorMessage(previewMutation.error, "Unable to preview this plan") : null}
              />
            </div>

            {!preview && !previewMutation.isPending && (
              <>
                <div className="mb-4 mt-9 flex items-center gap-3">
                  <span className="font-mono text-[10px] font-medium uppercase tracking-[.16em] text-zinc-600">Examples</span>
                  <div className="h-px flex-1 bg-gradient-to-r from-white/[.08] to-transparent" />
                  <span className="text-[10px] text-zinc-700">Start with a reusable procedure</span>
                </div>
                <TemplateCards onSelect={selectTemplate} />
              </>
            )}

            {previewMutation.isPending && (
              <div className="mt-7 rounded-2xl border border-white/[.07] bg-[#0d0f17]/80 p-5" aria-live="polite">
                <div className="flex items-center gap-3 text-sm text-zinc-300">
                  <span className="size-4 animate-spin rounded-full border-2 border-violet-300/20 border-t-violet-300" />
                  Generating a structured preview…
                </div>
                <div className="mt-5 space-y-3">
                  <div className="h-20 animate-pulse rounded-xl bg-white/[.025]" />
                  <div className="h-28 animate-pulse rounded-xl bg-white/[.025]" />
                </div>
              </div>
            )}

            {preview && (
              <motion.div id="plan-preview" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="mt-8 scroll-mt-24">
                <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
                  <div>
                    <Badge variant="violet" className="mb-2 w-fit">Plan preview</Badge>
                    <h2 className="text-lg font-semibold text-zinc-100">Review before saving</h2>
                    <p className="mt-1 text-xs text-zinc-600">Check every input, request, dependency, domain, and risk.</p>
                  </div>
                  <Button variant="ghost" size="sm" onClick={() => setPreview(null)}>Discard preview</Button>
                </div>

                <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_320px]">
                  <div className="rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-4 sm:p-5">
                    <PlanPreview plan={preview.plan} risk={preview.risk} />
                  </div>
                  <aside className="h-fit rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-5 lg:sticky lg:top-24">
                    <h3 className="text-sm font-semibold text-zinc-100">Save to My Runbooks</h3>
                    <p className="mt-1.5 text-[11px] leading-5 text-zinc-600">Give this reviewed plan a name you can find later.</p>
                    <div className="mt-4">
                      <label htmlFor="runbook-name" className="mb-1.5 block text-xs font-medium text-zinc-300">Name <span className="text-rose-300">*</span></label>
                      <Input id="runbook-name" value={name} maxLength={200} required onChange={(event) => setName(event.target.value)} placeholder="Post to author lookup" />
                    </div>
                    <div className="mt-4">
                      <label htmlFor="runbook-description" className="mb-1.5 block text-xs font-medium text-zinc-300">Description</label>
                      <Textarea id="runbook-description" value={description} maxLength={2_000} onChange={(event) => setDescription(event.target.value)} className="min-h-24" placeholder="What this runbook does and when to use it" />
                    </div>
                    <ConnectionSelector
                      plan={preview.plan}
                      connections={connections.data ?? []}
                      selectedIds={connectionIds}
                      onChange={setConnectionIds}
                      loading={connections.isLoading}
                    />
                    {createMutation.isError && <div role="alert" className="mt-4 rounded-lg border border-rose-400/15 bg-rose-400/[.05] px-3 py-2 text-xs text-rose-300">{errorMessage(createMutation.error, "Unable to save this runbook")}</div>}
                    <Button variant="primary" className="mt-5 w-full" onClick={save} disabled={!name.trim() || createMutation.isPending}>
                      {createMutation.isPending ? <><span className="size-3.5 animate-spin rounded-full border-2 border-white/25 border-t-white" /> Saving runbook</> : <><BookOpen className="size-3.5" /> Save runbook</>}
                    </Button>
                    <p className="mt-3 text-center text-[9px] leading-4 text-zinc-700">The stored plan is revalidated at execution time and runs without calling AI again.</p>
                  </aside>
                </div>
              </motion.div>
            )}
          </TabsContent>
        </Tabs>
      </div>

      <RunbookRunDialog runbook={runTarget} onOpenChange={(open) => !open && setRunTarget(null)} />
      <RunbookEditDialog
        runbook={editTarget}
        pending={editMutation.isPending}
        error={editMutation.isError ? errorMessage(editMutation.error, "Unable to update this runbook") : null}
        onOpenChange={(open) => !open && setEditTarget(null)}
        onSave={(id, update) => editMutation.mutate({ id, update })}
      />
    </div>
  );
}
