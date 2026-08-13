"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, Cable, Edit3, Globe2, KeyRound, LockKeyhole, Plus, ShieldAlert, Trash2 } from "lucide-react";
import { useState } from "react";
import { ConnectionForm } from "@/components/connections/ConnectionForm";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { api, ApiError } from "@/lib/api";
import type { Connection, ConnectionCreate, ConnectionUpdate } from "@/lib/types";

function message(error: unknown, fallback: string) {
  if (error instanceof ApiError || error instanceof Error) return error.message;
  return fallback;
}

export default function ConnectionsPage() {
  const queryClient = useQueryClient();
  const connections = useQuery({ queryKey: ["connections"], queryFn: api.listConnections });
  const [editor, setEditor] = useState<Connection | "create" | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);

  const save = useMutation({
    mutationFn: (payload: ConnectionCreate | ConnectionUpdate) =>
      editor === "create"
        ? api.createConnection(payload as ConnectionCreate)
        : api.updateConnection((editor as Connection).id, payload as ConnectionUpdate),
    onSuccess: (connection) => {
      void queryClient.invalidateQueries({ queryKey: ["connections"] });
      void queryClient.invalidateQueries({ queryKey: ["runbooks"] });
      setNotice(editor === "create" ? `Saved “${connection.name}”. The secret is encrypted and no longer visible.` : `Updated “${connection.name}”.`);
      setEditor(null);
    },
  });
  const remove = useMutation({
    mutationFn: api.deleteConnection,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["connections"] });
      setDeleteError(null);
      setNotice("Connection deleted.");
    },
    onError: (error) => setDeleteError(message(error, "Unable to delete this connection")),
  });

  const editingConnection = editor && editor !== "create" ? editor : null;

  return (
    <div className="mx-auto max-w-6xl px-5 pb-16 pt-10 sm:px-8">
      <div className="flex flex-col gap-5 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <Badge variant="violet" className="mb-3 w-fit gap-2"><LockKeyhole className="size-3" /> Encrypted credentials</Badge>
          <h1 className="text-2xl font-semibold tracking-[-.03em] text-zinc-100 sm:text-3xl">API Connections</h1>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-zinc-500">Store bearer tokens or API-key headers once, then bind them to runbooks by exact API origin.</p>
        </div>
        <Button variant="primary" onClick={() => { save.reset(); setEditor("create"); }}><Plus className="size-4" /> New connection</Button>
      </div>

      <div className="mt-6 flex items-start gap-3 rounded-xl border border-amber-400/20 bg-amber-400/[.05] p-4 text-xs leading-5 text-amber-100/70">
        <ShieldAlert className="mt-0.5 size-4 shrink-0 text-amber-300" />
        <div><span className="font-medium text-amber-200">Local-first security boundary.</span> Connections are intended for local APILoom installations. Do not expose this instance publicly without authentication.</div>
      </div>

      {notice && <div role="status" className="mt-5 rounded-xl border border-emerald-400/15 bg-emerald-400/[.045] px-4 py-3 text-xs text-emerald-300">{notice}</div>}
      {deleteError && (
        <div role="alert" className="mt-5 flex items-start gap-2 rounded-xl border border-rose-400/15 bg-rose-400/[.045] px-4 py-3 text-xs leading-5 text-rose-200">
          <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
          <div><span className="font-medium">Connection not deleted.</span> {deleteError} Unbind it from every runbook first, then try again.</div>
        </div>
      )}

      {connections.isLoading && <div className="mt-7 grid gap-4 md:grid-cols-2 xl:grid-cols-3">{Array.from({ length: 3 }).map((_, index) => <div key={index} className="h-52 animate-pulse rounded-2xl bg-white/[.025]" />)}</div>}
      {connections.isError && (
        <div role="alert" className="mt-7 rounded-2xl border border-rose-400/15 bg-rose-400/[.045] p-5 text-sm text-rose-200">
          Connections unavailable. <span className="text-rose-200/60">{message(connections.error, "The API could not load connection metadata.")}</span>
        </div>
      )}
      {!connections.isLoading && !connections.isError && connections.data?.length === 0 && (
        <div className="mt-7 rounded-2xl border border-dashed border-white/[.09] bg-white/[.015] px-5 py-16 text-center">
          <div className="mx-auto grid size-12 place-items-center rounded-xl border border-violet-400/15 bg-violet-500/[.06]"><Cable className="size-5 text-violet-300" /></div>
          <h2 className="mt-4 text-base font-semibold text-zinc-200">No API connections yet</h2>
          <p className="mx-auto mt-2 max-w-md text-xs leading-5 text-zinc-600">Create an encrypted, exact-origin connection when a runbook needs authenticated API access.</p>
          <Button variant="primary" className="mt-5" onClick={() => { save.reset(); setEditor("create"); }}><Plus className="size-3.5" /> Create connection</Button>
        </div>
      )}
      {(connections.data?.length ?? 0) > 0 && (
        <div className="mt-7 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {connections.data?.map((connection) => (
            <article key={connection.id} className="flex flex-col rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-5">
              <div className="flex items-start gap-3">
                <div className="grid size-9 shrink-0 place-items-center rounded-xl border border-violet-400/15 bg-violet-500/[.06]"><KeyRound className="size-4 text-violet-300" /></div>
                <div className="min-w-0 flex-1"><h2 className="truncate text-sm font-semibold text-zinc-100">{connection.name}</h2><p className="mt-1 text-[10px] text-zinc-600">Secret stored encrypted · never displayed</p></div>
                <Badge>{connection.auth_type === "BEARER" ? "Bearer" : "API key"}</Badge>
              </div>
              <div className="mt-5 rounded-xl border border-white/[.06] bg-black/15 p-3">
                <div className="flex items-center gap-2 text-[9px] uppercase tracking-[.12em] text-zinc-600"><Globe2 className="size-3" /> Exact allowed origin</div>
                <div className="mt-2 break-all font-mono text-[10px] text-cyan-300/80">{connection.allowed_origin}</div>
                {connection.header_name && <div className="mt-2 text-[10px] text-zinc-600">Header: <code className="text-zinc-400">{connection.header_name}</code></div>}
              </div>
              <div className="mt-auto flex gap-2 pt-5">
                <Button variant="outline" size="sm" className="flex-1" onClick={() => { save.reset(); setEditor(connection); }}><Edit3 className="size-3" /> Edit / rotate</Button>
                <Button variant="ghost" size="icon" className="size-8 hover:text-rose-300" aria-label={`Delete ${connection.name}`} onClick={() => {
                  setDeleteError(null);
                  if (window.confirm(`Delete “${connection.name}”?`)) remove.mutate(connection.id);
                }}><Trash2 className="size-3.5" /></Button>
              </div>
            </article>
          ))}
        </div>
      )}

      <Dialog open={Boolean(editor)} onOpenChange={(open) => !open && setEditor(null)}>
        <DialogContent>
          <DialogTitle>{editor === "create" ? "Create encrypted connection" : "Edit connection"}</DialogTitle>
          <DialogDescription>{editor === "create" ? "The secret is sent once for encryption and is never returned." : "Metadata can be edited here. The secret remains blank unless you deliberately rotate it."}</DialogDescription>
          {editor && <ConnectionForm connection={editingConnection} pending={save.isPending} error={save.isError ? message(save.error, "Unable to save connection") : null} onCancel={() => setEditor(null)} onSubmit={(payload) => save.mutate(payload)} />}
        </DialogContent>
      </Dialog>
    </div>
  );
}
