import { CheckCircle2, CircleAlert, CircleSlash2, HelpCircle, LoaderCircle, Octagon, Timer } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { WorkflowStatus } from "@/lib/types";

const styles: Record<WorkflowStatus, { label: string; className: string; icon: typeof Timer }> = {
  PENDING: { label: "Queued", className: "border-amber-400/20 bg-amber-400/10 text-amber-300", icon: Timer },
  RUNNING: { label: "Running", className: "border-cyan-400/20 bg-cyan-400/10 text-cyan-300", icon: LoaderCircle },
  CANCELLING: { label: "Cancelling", className: "border-amber-400/20 bg-amber-400/10 text-amber-200", icon: LoaderCircle },
  CANCELLED: { label: "Cancelled", className: "border-zinc-400/20 bg-zinc-400/10 text-zinc-200", icon: CircleSlash2 },
  COMPLETED: {
    label: "Completed",
    className: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
    icon: CheckCircle2,
  },
  FAILED: { label: "Failed", className: "border-rose-400/20 bg-rose-400/10 text-rose-300", icon: CircleAlert },
  INTERRUPTED: { label: "Interrupted", className: "border-orange-400/20 bg-orange-400/10 text-orange-200", icon: Octagon },
  UNKNOWN_OUTCOME: { label: "Outcome unknown", className: "border-fuchsia-400/20 bg-fuchsia-400/10 text-fuchsia-200", icon: HelpCircle },
};

export function StatusBadge({ status, compact = false }: { status: WorkflowStatus; compact?: boolean }) {
  const config = styles[status];
  const Icon = config.icon;
  return (
    <Badge className={cn("gap-1.5", config.className)}>
      <Icon className={cn("size-3", (status === "RUNNING" || status === "CANCELLING") && "animate-spin")} />
      {!compact && config.label}
    </Badge>
  );
}
