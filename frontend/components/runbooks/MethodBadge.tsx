import type { HttpMethod } from "@/lib/types";
import { cn, MUTATING_METHODS } from "@/lib/utils";

export function MethodBadge({ method, className }: { method: HttpMethod; className?: string }) {
  const mutating = MUTATING_METHODS.has(method);
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center rounded border px-1.5 font-mono text-[9px] font-semibold tracking-wide",
        mutating
          ? "border-amber-400/20 bg-amber-400/[.08] text-amber-300"
          : "border-cyan-400/15 bg-cyan-400/[.06] text-cyan-300",
        className,
      )}
    >
      {method}
    </span>
  );
}
