"use client";

import { Highlight, themes } from "prism-react-renderer";
import { ArrowRight, Braces, CheckCircle2, Copy, Database, GitBranch, Radio } from "lucide-react";
import { useMemo, useState } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { AssertionResults } from "@/components/workflows/AssertionResults";
import { extractVariableReferences } from "@/lib/utils";
import type { AuditLog, ExecutionStep } from "@/lib/types";

function JsonCode({ value }: { value: unknown }) {
  const code = JSON.stringify(value, null, 2) ?? "{}";
  const [copied, setCopied] = useState(false);
  return (
    <div className="group relative overflow-hidden rounded-xl border border-white/[.07] bg-[#07090e]">
      <Button
        variant="ghost"
        size="icon"
        className="absolute right-2 top-2 z-10 size-7 opacity-0 group-hover:opacity-100"
        onClick={async () => {
          await navigator.clipboard.writeText(code);
          setCopied(true);
          window.setTimeout(() => setCopied(false), 1_200);
        }}
        aria-label="Copy JSON"
      >
        {copied ? <CheckCircle2 className="size-3 text-emerald-300" /> : <Copy className="size-3" />}
      </Button>
      <Highlight theme={themes.vsDark} code={code} language="json">
        {({ tokens, getLineProps, getTokenProps }) => (
          <pre className="max-h-[54vh] overflow-auto p-4 font-mono text-[11px] leading-5">
            {tokens.map((line, lineIndex) => (
              <div key={lineIndex} {...getLineProps({ line })}>
                <span className="mr-4 inline-block w-5 select-none text-right text-zinc-800">{lineIndex + 1}</span>
                {line.map((token, tokenIndex) => (
                  <span key={tokenIndex} {...getTokenProps({ token })} />
                ))}
              </div>
            ))}
          </pre>
        )}
      </Highlight>
    </div>
  );
}

interface StepInspectorProps {
  step: ExecutionStep | null;
  logs: AuditLog[];
  onClose: () => void;
}

export function StepInspector({ step, logs, onClose }: StepInspectorProps) {
  const variableReferences = useMemo(() => {
    if (!step) return [];
    const requestRefs = extractVariableReferences({ url: step.url, headers: step.headers, payload: step.payload });
    const logRefs = logs
      .filter((log) => log.step_id === step.id)
      .flatMap((log) => log.message.match(/\{\{[^}]+\}\}/g) ?? []);
    return [...new Set([...requestRefs, ...logRefs])];
  }, [step, logs]);

  return (
    <Sheet open={Boolean(step)} onOpenChange={(open) => !open && onClose()}>
      <SheetContent className="max-w-xl overflow-y-auto p-0">
        {step && (
          <>
            <div className="sticky top-0 z-10 border-b border-white/[.07] bg-[#090b11]/95 px-5 py-4 backdrop-blur-xl">
              <div className="flex items-center gap-2">
                <Badge variant="violet">Step {step.step_order}</Badge>
                <Badge>{step.method}</Badge>
                {step.response_status && <Badge variant="emerald">HTTP {step.response_status}</Badge>}
              </div>
              <SheetTitle className="mt-3 truncate text-base font-semibold text-zinc-100">Request inspector</SheetTitle>
              <SheetDescription className="mt-1 truncate font-mono text-[10px] text-zinc-600">{step.url}</SheetDescription>
            </div>

            <div className="p-5">
              <Tabs defaultValue="request">
                <TabsList className="grid w-full grid-cols-4">
                  <TabsTrigger value="request">Request</TabsTrigger>
                  <TabsTrigger value="response">Response</TabsTrigger>
                  <TabsTrigger value="assertions">Assertions</TabsTrigger>
                  <TabsTrigger value="lineage">Lineage</TabsTrigger>
                </TabsList>
                <TabsContent value="request">
                  <div className="mb-3 flex items-center gap-2 text-xs text-zinc-500">
                    <Braces className="size-3.5 text-violet-300" /> Interpolated request envelope
                  </div>
                  <JsonCode value={{ method: step.method, url: step.url, headers: step.headers, payload: step.payload }} />
                </TabsContent>
                <TabsContent value="response">
                  <div className="mb-3 flex items-center gap-2 text-xs text-zinc-500">
                    <Database className="size-3.5 text-emerald-300" /> Persisted response body
                  </div>
                  <JsonCode value={{ status: step.response_status, data: step.output_data }} />
                </TabsContent>
                <TabsContent value="assertions">
                  <AssertionResults assertions={step.assertions} />
                </TabsContent>
                <TabsContent value="lineage">
                  <div className="rounded-xl border border-white/[.07] bg-white/[.02] p-4">
                    <div className="flex items-center gap-2">
                      <GitBranch className="size-4 text-cyan-300" />
                      <h3 className="text-sm font-medium text-zinc-200">Variable lineage</h3>
                    </div>
                    <p className="mt-2 text-xs leading-5 text-zinc-600">
                      References resolved from prior step outputs before this request was dispatched.
                    </p>
                    <div className="mt-4 space-y-2">
                      {variableReferences.length > 0 ? (
                        variableReferences.map((reference) => (
                          <div key={reference} className="flex items-center gap-2 rounded-lg border border-cyan-400/10 bg-cyan-400/[.04] p-3">
                            <Radio className="size-3.5 text-cyan-300" />
                            <code className="text-[11px] text-cyan-200">{reference}</code>
                            <ArrowRight className="ml-auto size-3 text-zinc-700" />
                            <span className="text-[10px] text-emerald-300">resolved</span>
                          </div>
                        ))
                      ) : (
                        <div className="rounded-lg border border-dashed border-white/[.08] p-6 text-center text-xs text-zinc-600">
                          This step has no upstream variables.
                        </div>
                      )}
                    </div>
                  </div>
                  <div className="mt-4 rounded-xl border border-white/[.07] bg-[#07090e] p-4">
                    <div className="font-mono text-[9px] uppercase tracking-[.12em] text-zinc-600">Step audit events</div>
                    <div className="mt-3 space-y-2">
                      {logs.filter((log) => log.step_id === step.id).map((log) => (
                        <div key={log.id} className="flex gap-2 text-[11px] leading-5 text-zinc-500">
                          <span className={log.level === "WARN" ? "text-amber-300" : log.level === "ERROR" ? "text-rose-300" : "text-cyan-300"}>[{log.level}]</span>
                          <span>{log.message}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </TabsContent>
              </Tabs>
            </div>
          </>
        )}
      </SheetContent>
    </Sheet>
  );
}
