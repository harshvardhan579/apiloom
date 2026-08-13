import { cva, type VariantProps } from "class-variance-authority";
import type { HTMLAttributes } from "react";
import { cn } from "@/lib/utils";

const badgeVariants = cva(
  "inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-[.08em]",
  {
    variants: {
      variant: {
        default: "border-white/10 bg-white/[.05] text-zinc-300",
        emerald: "border-emerald-400/20 bg-emerald-400/10 text-emerald-300",
        cyan: "border-cyan-400/20 bg-cyan-400/10 text-cyan-300",
        amber: "border-amber-400/20 bg-amber-400/10 text-amber-300",
        rose: "border-rose-400/20 bg-rose-400/10 text-rose-300",
        violet: "border-violet-400/20 bg-violet-400/10 text-violet-300",
        blue: "border-blue-400/20 bg-blue-400/10 text-blue-300",
      },
    },
    defaultVariants: { variant: "default" },
  },
);

interface BadgeProps extends HTMLAttributes<HTMLDivElement>, VariantProps<typeof badgeVariants> {}

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <div className={cn(badgeVariants({ variant }), className)} {...props} />;
}
