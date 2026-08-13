"use client";

import { motion } from "framer-motion";
import { ArrowUpRight, GitBranch, RefreshCcw, ShieldCheck, Users } from "lucide-react";
import { cn } from "@/lib/utils";

export interface WorkflowTemplate {
  title: string;
  description: string;
  prompt: string;
  steps: number;
  accent: "violet" | "cyan" | "emerald";
  icon: typeof Users;
}

export const workflowTemplates: WorkflowTemplate[] = [
  {
    title: "Create → Verify",
    description: "Create a record from reusable inputs, then verify the returned resource.",
    prompt:
      "POST {\"name\": \"{{input.customer_name}}\"} to https://httpbin.org/anything/users, then GET https://httpbin.org/anything/users/{{step_1.output.json.name}} to verify the created record.",
    steps: 2,
    accent: "violet",
    icon: Users,
  },
  {
    title: "Post → Author",
    description: "Read a post, extract userId, then fetch the associated author.",
    prompt:
      "First GET https://jsonplaceholder.typicode.com/posts/{{input.post_id}}. Then GET https://jsonplaceholder.typicode.com/users/{{step_1.output.userId}} using the userId from step 1.",
    steps: 2,
    accent: "cyan",
    icon: GitBranch,
  },
  {
    title: "Resilient Fetch",
    description: "Run a chained API lookup with automatic transient-failure recovery.",
    prompt:
      "GET https://jsonplaceholder.typicode.com/todos/{{input.todo_id}}, then use {{step_1.output.userId}} to GET https://jsonplaceholder.typicode.com/users/{{step_1.output.userId}}.",
    steps: 2,
    accent: "emerald",
    icon: RefreshCcw,
  },
];

const accentStyles = {
  violet: "from-violet-500/15 text-violet-300 group-hover:border-violet-400/25",
  cyan: "from-cyan-500/15 text-cyan-300 group-hover:border-cyan-400/25",
  emerald: "from-emerald-500/15 text-emerald-300 group-hover:border-emerald-400/25",
};

export function TemplateCards({ onSelect }: { onSelect: (template: WorkflowTemplate) => void }) {
  return (
    <div className="grid gap-3 md:grid-cols-3">
      {workflowTemplates.map((template, index) => {
        const Icon = template.icon;
        return (
          <motion.button
            key={template.title}
            type="button"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.28 + index * 0.07, duration: 0.4 }}
            onClick={() => onSelect(template)}
            className={cn(
              "group relative overflow-hidden rounded-xl border border-white/[.07] bg-[#0c0e15]/75 p-4 text-left transition hover:-translate-y-0.5 hover:bg-[#0f121b]",
              accentStyles[template.accent],
            )}
          >
            <div className={cn("absolute inset-0 bg-gradient-to-br to-transparent opacity-70", accentStyles[template.accent])} />
            <div className="relative">
              <div className="flex items-start justify-between">
                <div className="grid size-8 place-items-center rounded-lg border border-current/15 bg-black/15">
                  <Icon className="size-4" />
                </div>
                <ArrowUpRight className="size-3.5 text-zinc-700 transition group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-zinc-400" />
              </div>
              <h3 className="mt-4 text-sm font-medium text-zinc-200">{template.title}</h3>
              <p className="mt-1.5 min-h-10 text-[11px] leading-relaxed text-zinc-500">{template.description}</p>
              <div className="mt-3 flex items-center gap-2 font-mono text-[9px] uppercase tracking-[.1em] text-zinc-600">
                <ShieldCheck className="size-3" /> Validated ordered plan
                <span className="ml-auto">{template.steps} steps</span>
              </div>
            </div>
          </motion.button>
        );
      })}
    </div>
  );
}
