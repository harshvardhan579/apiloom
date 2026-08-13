"use client";

import { useEffect, useState } from "react";
import { Edit3 } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { ConnectionSelector } from "@/components/connections/ConnectionSelector";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { Runbook, RunbookUpdate } from "@/lib/types";
import { api } from "@/lib/api";

export function RunbookEditDialog({
  runbook,
  pending,
  error,
  onOpenChange,
  onSave,
}: {
  runbook: Runbook | null;
  pending: boolean;
  error: string | null;
  onOpenChange: (open: boolean) => void;
  onSave: (id: string, update: RunbookUpdate) => void;
}) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [connectionIds, setConnectionIds] = useState<string[]>([]);
  const connections = useQuery({
    queryKey: ["connections"],
    queryFn: api.listConnections,
    enabled: Boolean(runbook),
  });

  useEffect(() => {
    if (runbook) {
      setName(runbook.name);
      setDescription(runbook.description);
      setConnectionIds((runbook.connections ?? []).map((connection) => connection.id));
    }
  }, [runbook]);

  return (
    <Dialog open={Boolean(runbook)} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogTitle className="flex items-center gap-2"><Edit3 className="size-4 text-violet-300" /> Edit runbook details</DialogTitle>
        <DialogDescription>Update library metadata and exact-origin credential bindings. The reviewed plan will not change.</DialogDescription>
        {runbook && (
          <form
            className="mt-5 space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              onSave(runbook.id, { name: name.trim(), description: description.trim(), connection_ids: connectionIds });
            }}
          >
            <div>
              <label htmlFor="edit-runbook-name" className="mb-1.5 block text-xs font-medium text-zinc-300">Name</label>
              <Input id="edit-runbook-name" value={name} maxLength={200} required onChange={(event) => setName(event.target.value)} />
            </div>
            <ConnectionSelector
              plan={runbook.plan}
              connections={connections.data ?? []}
              selectedIds={connectionIds}
              onChange={setConnectionIds}
              loading={connections.isLoading}
            />
            <div>
              <label htmlFor="edit-runbook-description" className="mb-1.5 block text-xs font-medium text-zinc-300">Description</label>
              <Textarea id="edit-runbook-description" value={description} maxLength={2_000} className="min-h-24" onChange={(event) => setDescription(event.target.value)} />
            </div>
            {error && <div role="alert" className="rounded-lg border border-rose-400/15 bg-rose-400/[.05] px-3 py-2 text-xs text-rose-300">{error}</div>}
            <div className="flex justify-end gap-2 border-t border-white/[.06] pt-4">
              <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>Cancel</Button>
              <Button type="submit" variant="primary" disabled={pending || !name.trim()}>
                {pending ? "Saving…" : "Save details"}
              </Button>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
