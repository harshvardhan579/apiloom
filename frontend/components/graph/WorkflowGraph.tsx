"use client";

import {
  Background,
  BackgroundVariant,
  Controls,
  MarkerType,
  Position,
  MiniMap,
  ReactFlow,
  type Edge,
  type NodeTypes,
} from "@xyflow/react";
import { motion } from "framer-motion";
import { Network, Sparkles } from "lucide-react";
import { useMemo } from "react";
import { CustomStepNode, type StepNode } from "@/components/graph/CustomStepNode";
import { countStepRetries, deriveStepStatus } from "@/lib/utils";
import type { AuditLog, ExecutionStep, WorkflowStatus } from "@/lib/types";

const nodeTypes: NodeTypes = { stepNode: CustomStepNode };

interface WorkflowGraphProps {
  steps: ExecutionStep[];
  logs: AuditLog[];
  status: WorkflowStatus;
  selectedStepId: string | null;
  onSelectStep: (step: ExecutionStep) => void;
}

export function WorkflowGraph({ steps, logs, status, selectedStepId, onSelectStep }: WorkflowGraphProps) {
  const lastStepOrder = Math.max(0, ...steps.map((step) => step.step_order));
  const nodes = useMemo<StepNode[]>(
    () =>
      steps.map((step, index) => {
        const columns = Math.min(4, steps.length);
        const row = Math.floor(index / columns);
        const offset = index % columns;
        const rowLength = Math.min(columns, steps.length - row * columns);
        const column = row % 2 === 0 ? offset : columns - 1 - offset;
        const startsNewRow = row > 0 && offset === 0;
        const endsRow = offset === rowLength - 1 && index < steps.length - 1;

        return {
          id: step.id,
          type: "stepNode",
          position: { x: column * 310, y: 55 + row * 175 },
          selected: step.id === selectedStepId,
          focusable: false,
          data: {
            step,
            status: deriveStepStatus(step, status, lastStepOrder),
            retryCount: countStepRetries(step.id, logs),
            targetPosition: startsNewRow ? Position.Top : row % 2 === 0 ? Position.Left : Position.Right,
            sourcePosition: endsRow ? Position.Bottom : row % 2 === 0 ? Position.Right : Position.Left,
            onInspect: () => onSelectStep(step),
          },
        };
      }),
    [steps, logs, status, selectedStepId, lastStepOrder, onSelectStep],
  );

  const edges = useMemo<Edge[]>(
    () =>
      steps.slice(0, -1).map((step, index) => {
        const next = steps[index + 1];
        const active = status === "RUNNING" && next.response_status === null;
        return {
          id: `${step.id}-${next.id}`,
          source: step.id,
          target: next.id,
          type: "smoothstep",
          animated: active,
          style: { stroke: active ? "#22d3ee" : "#5b5674", strokeWidth: 1.5 },
          markerEnd: { type: MarkerType.ArrowClosed, color: active ? "#22d3ee" : "#5b5674", width: 16, height: 16 },
        };
      }),
    [steps, status],
  );

  if (steps.length === 0) {
    return (
      <div className="relative grid h-[430px] place-items-center overflow-hidden rounded-xl bg-grid-fade bg-[size:38px_38px]">
        <div className="absolute inset-0 bg-gradient-to-b from-transparent via-[#0b0d13]/30 to-[#0b0d13]" />
        <motion.div
          initial={{ opacity: 0, scale: 0.96 }}
          animate={{ opacity: 1, scale: 1 }}
          className="relative text-center"
        >
          <div className="relative mx-auto grid size-14 place-items-center rounded-2xl border border-violet-400/20 bg-violet-500/[.07]">
            <div className="absolute inset-0 animate-ping rounded-2xl border border-violet-400/10" />
            <Sparkles className="size-5 text-violet-300" />
          </div>
          <p className="mt-4 text-sm font-medium text-zinc-300">Planner is preparing ordered steps</p>
          <p className="mt-1 text-xs text-zinc-600">Validated requests will appear here when the plan is ready.</p>
        </motion.div>
      </div>
    );
  }

  return (
    <div className="h-[430px] overflow-hidden rounded-xl bg-[#090b11]">
      <ReactFlow<StepNode, Edge>
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        onNodeClick={(_, node) => onSelectStep(node.data.step)}
        fitView
        fitViewOptions={{ padding: 0.16, maxZoom: 1.15 }}
        minZoom={0.3}
        maxZoom={1.6}
        proOptions={{ hideAttribution: true }}
      >
        <Background variant={BackgroundVariant.Dots} color="#242735" gap={24} size={1} />
        <Controls position="bottom-left" showInteractive={false} />
        <MiniMap
          position="bottom-right"
          pannable
          zoomable
          nodeColor={(node) => (node.id === selectedStepId ? "#8b5cf6" : "#3f3f46")}
          maskColor="rgba(7,8,12,.74)"
        />
        <div className="pointer-events-none absolute left-4 top-4 z-10 flex items-center gap-2 rounded-lg border border-white/[.06] bg-[#0b0d13]/80 px-3 py-2 backdrop-blur" aria-hidden="true">
          <Network className="size-3.5 text-violet-300" />
          <span className="font-mono text-[9px] uppercase tracking-[.12em] text-zinc-500">Execution topology</span>
          <span className="ml-2 rounded bg-white/[.05] px-1.5 py-0.5 font-mono text-[9px] text-zinc-500">{steps.length} nodes</span>
        </div>
      </ReactFlow>
    </div>
  );
}
