import { motion } from "framer-motion";
import {
  AlertTriangle,
  Braces,
  Cable,
  Clock3,
  Edit3,
  GitBranch,
  Globe2,
  Play,
  Star,
  Trash2,
} from "lucide-react";
import Link from "next/link";
import { MethodBadge } from "@/components/runbooks/MethodBadge";
import { StatusBadge } from "@/components/status-badge";
import { Button } from "@/components/ui/button";
import type { Runbook } from "@/lib/types";
import { cn, relativeTime } from "@/lib/utils";

interface RunbookCardProps {
  runbook: Runbook;
  index: number;
  favoritePending?: boolean;
  onRun: (runbook: Runbook) => void;
  onEdit: (runbook: Runbook) => void;
  onDelete: (runbook: Runbook) => void;
  onToggleFavorite: (runbook: Runbook) => void;
}

export function RunbookCard({
  runbook,
  index,
  favoritePending,
  onRun,
  onEdit,
  onDelete,
  onToggleFavorite,
}: RunbookCardProps) {
  return (
    <motion.article
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.3, delay: Math.min(index * 0.04, 0.2) }}
      className="group flex h-full flex-col rounded-2xl border border-white/[.075] bg-[#0d0f17]/85 p-5 shadow-[0_20px_70px_rgba(0,0,0,.2)] transition hover:border-white/[.13] hover:bg-[#0f121b]"
    >
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold text-zinc-100">
            <Link href={`/runbooks/${runbook.id}`} className="transition hover:text-violet-300">{runbook.name}</Link>
          </h2>
          <p className="mt-1.5 line-clamp-2 min-h-10 text-xs leading-5 text-zinc-500">
            {runbook.description || "No description yet."}
          </p>
        </div>
        <button
          type="button"
          onClick={() => onToggleFavorite(runbook)}
          disabled={favoritePending}
          className={cn(
            "grid size-8 shrink-0 place-items-center rounded-lg border transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400/70 disabled:opacity-50",
            runbook.is_favorite
              ? "border-amber-400/20 bg-amber-400/[.08] text-amber-300"
              : "border-white/[.07] bg-white/[.025] text-zinc-600 hover:text-amber-300",
          )}
          aria-label={runbook.is_favorite ? `Remove ${runbook.name} from favorites` : `Add ${runbook.name} to favorites`}
          aria-pressed={runbook.is_favorite}
        >
          <Star className={cn("size-3.5", runbook.is_favorite && "fill-current")} />
        </button>
      </div>

      <div className="mt-4 flex flex-wrap gap-1.5">
        {runbook.methods.map((method) => <MethodBadge key={method} method={method} />)}
        {runbook.requires_confirmation && (
          <span className="inline-flex h-5 items-center gap-1 rounded border border-amber-400/15 bg-amber-400/[.06] px-1.5 text-[9px] text-amber-300">
            <AlertTriangle className="size-2.5" /> Confirm
          </span>
        )}
      </div>

      <div className="mt-4 grid grid-cols-2 gap-2 text-[10px] text-zinc-600">
        <div className="flex items-center gap-1.5 rounded-lg bg-white/[.025] px-2.5 py-2">
          <GitBranch className="size-3 text-violet-400/70" /> {runbook.step_count} {runbook.step_count === 1 ? "step" : "steps"}
        </div>
        <div className="flex items-center gap-1.5 rounded-lg bg-white/[.025] px-2.5 py-2">
          <Braces className="size-3 text-cyan-400/70" /> {runbook.input_count} {runbook.input_count === 1 ? "input" : "inputs"}
        </div>
      </div>

      {runbook.domains.length > 0 && (
        <div className="mt-3 flex min-w-0 items-center gap-1.5 text-[10px] text-zinc-600">
          <Globe2 className="size-3 shrink-0" />
          <span className="truncate" title={runbook.domains.join(", ")}>{runbook.domains.join(", ")}</span>
        </div>
      )}

      <div className="mt-2 flex min-w-0 items-center gap-1.5 text-[10px] text-zinc-600">
        <Cable className="size-3 shrink-0" />
        {(runbook.connections?.length ?? 0) > 0 ? (
          <span className="truncate" title={runbook.connections?.map((connection) => connection.allowed_origin).join(", ")}>
            {runbook.connections?.length} connected {(runbook.connections?.length ?? 0) === 1 ? "origin" : "origins"}
          </span>
        ) : <span>Runs without a saved connection</span>}
      </div>

      <div className="mt-auto pt-5">
        <div className="mb-3 flex min-h-5 items-center gap-2 border-t border-white/[.06] pt-3">
          {runbook.last_execution_status ? (
            <>
              <StatusBadge status={runbook.last_execution_status} compact />
              {runbook.last_executed_at && (
                <span className="ml-auto flex items-center gap-1 text-[9px] text-zinc-700">
                  <Clock3 className="size-2.5" /> {relativeTime(runbook.last_executed_at)}
                </span>
              )}
            </>
          ) : (
            <span className="text-[10px] text-zinc-700">Never run</span>
          )}
        </div>
        <div className="flex gap-2">
          <Button type="button" variant="primary" size="sm" className="flex-1" onClick={() => onRun(runbook)}>
            <Play className="size-3" /> Run
          </Button>
          <Button asChild variant="ghost" size="sm"><Link href={`/runbooks/${runbook.id}`}>History</Link></Button>
          <Button type="button" variant="ghost" size="icon" className="size-8" onClick={() => onEdit(runbook)} aria-label={`Edit ${runbook.name}`}>
            <Edit3 className="size-3.5" />
          </Button>
          <Button type="button" variant="ghost" size="icon" className="size-8 hover:text-rose-300" onClick={() => onDelete(runbook)} aria-label={`Delete ${runbook.name}`}>
            <Trash2 className="size-3.5" />
          </Button>
        </div>
      </div>
    </motion.article>
  );
}
