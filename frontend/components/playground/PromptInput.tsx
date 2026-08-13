"use client";

import { AnimatePresence, motion } from "framer-motion";
import { ArrowUp, Braces, CornerDownLeft, Sparkles } from "lucide-react";
import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useStudioStore } from "@/lib/store";

interface PromptInputProps {
  onSubmit: (prompt: string) => void;
  isPending: boolean;
  error?: string | null;
}

export function PromptInput({ onSubmit, isPending, error }: PromptInputProps) {
  const value = useStudioStore((state) => state.promptDraft);
  const setValue = useStudioStore((state) => state.setPromptDraft);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const submit = () => {
    const prompt = value.trim();
    if (prompt && !isPending) onSubmit(prompt);
  };

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.985, y: 8 }}
      animate={{ opacity: 1, scale: 1, y: 0 }}
      transition={{ delay: 0.08, duration: 0.45 }}
      className="relative rounded-2xl bg-gradient-to-b from-white/[.14] to-white/[.04] p-px shadow-glow"
    >
      <div className="relative overflow-hidden rounded-[15px] bg-[#0c0e15]/95">
        <div className="flex items-center gap-2 border-b border-white/[.06] px-4 py-3">
          <div className="flex items-center gap-2 text-xs font-medium text-zinc-400">
            <Sparkles className="size-3.5 text-violet-300" /> Intent composer
          </div>
          <div className="ml-auto flex items-center gap-1.5 font-mono text-[9px] uppercase tracking-[.1em] text-zinc-600">
            <span className="rounded border border-white/[.08] bg-white/[.04] px-1.5 py-0.5">⌘</span>
            <span>+</span>
            <span className="rounded border border-white/[.08] bg-white/[.04] px-1.5 py-0.5">Enter</span>
          </div>
        </div>
        <Textarea
          ref={textareaRef}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
              event.preventDefault();
              submit();
            }
          }}
          placeholder="Describe a reusable API procedure… e.g. fetch post {{input.post_id}}, then hydrate its author from the returned userId."
          aria-label="Runbook procedure"
          className="min-h-[148px] border-0 bg-transparent px-5 py-5 text-[15px] leading-7 shadow-none focus:ring-0"
        />
        <div className="flex flex-wrap items-center gap-2 border-t border-white/[.06] px-4 py-3">
          <div className="flex items-center gap-2 rounded-md border border-white/[.06] bg-white/[.025] px-2 py-1.5 font-mono text-[9px] text-zinc-600">
            <Braces className="size-3 text-violet-400/70" />
            Preview only
          </div>
          <div className="hidden items-center gap-2 font-mono text-[9px] text-zinc-700 sm:flex">
            <CornerDownLeft className="size-3" /> New line with Enter
          </div>
          <Button
            variant="primary"
            className="ml-auto min-w-[142px]"
            onClick={submit}
            disabled={!value.trim() || isPending}
          >
            {isPending ? (
              <>
                <span className="size-3.5 animate-spin rounded-full border-2 border-white/25 border-t-white" />
                Building preview
              </>
            ) : (
              <>
                Preview plan <ArrowUp className="size-3.5" />
              </>
            )}
          </Button>
        </div>
        <AnimatePresence>
          {error && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="border-t border-rose-400/10 bg-rose-400/[.04] px-4 py-2 text-xs text-rose-300"
            >
              {error}
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </motion.div>
  );
}
