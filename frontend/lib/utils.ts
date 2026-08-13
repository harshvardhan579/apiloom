import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import type {
  AuditLog,
  AssertionResult,
  Connection,
  ExecutionStep,
  HttpMethod,
  JsonScalar,
  Runbook,
  RunbookRisk,
  StepStatus,
  WorkflowInput,
  WorkflowInputType,
  WorkflowPlan,
  WorkflowStatus,
} from "@/lib/types";

export const MUTATING_METHODS = new Set<HttpMethod>(["POST", "PUT", "PATCH", "DELETE"]);

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function deriveStepStatus(
  step: ExecutionStep,
  workflowStatus: WorkflowStatus,
  lastStepOrder: number,
): StepStatus {
  if (["CANCELLED", "INTERRUPTED", "UNKNOWN_OUTCOME"].includes(workflowStatus) && step.step_order === lastStepOrder) return "FAILED";
  if (step.assertions?.some((assertion) => !assertion.passed)) return "FAILED";
  if (step.response_status !== null) {
    return Object.prototype.hasOwnProperty.call(step.output_data, "error") ? "FAILED" : "COMPLETED";
  }
  if (workflowStatus === "FAILED" && step.step_order === lastStepOrder) return "FAILED";
  if ((workflowStatus === "RUNNING" || workflowStatus === "CANCELLING") && step.step_order === lastStepOrder) return "RUNNING";
  return "PENDING";
}

export function countStepRetries(stepId: string, logs: AuditLog[]): number {
  return logs.filter((log) => log.step_id === stepId && log.level === "WARN").length;
}

export function extractVariableReferences(value: unknown): string[] {
  const matches = JSON.stringify(value).match(/\{\{\s*step_\d+\.output(?:\.[A-Za-z0-9_-]+)*\s*\}\}/g);
  return [...new Set(matches ?? [])];
}

export function shortId(value: string): string {
  return value.slice(0, 8);
}

export function relativeTime(value: string): string {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(value).getTime()) / 1000));
  if (seconds < 5) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.floor(hours / 24)}d ago`;
}

export function formatTimestamp(value: string): string {
  return new Intl.DateTimeFormat("en-US", {
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  }).format(new Date(value));
}

export function derivePlanRisk(plan: WorkflowPlan): RunbookRisk {
  const methods = [...new Set(plan.steps.map((step) => step.method))];
  const domains = [
    ...new Set(
      plan.steps.flatMap((step) => {
        try {
          return [new URL(step.url).hostname];
        } catch {
          return [];
        }
      }),
    ),
  ];
  const mutatingSteps = plan.steps
    .filter((step) => MUTATING_METHODS.has(step.method))
    .map((step) => step.step_order);
  return {
    requires_confirmation: mutatingSteps.length > 0,
    methods,
    domains,
    mutating_steps: mutatingSteps,
  };
}

export function initialRunInputValues(
  inputs: WorkflowInput[],
  priorValues: Record<string, JsonScalar> = {},
): Record<string, JsonScalar> {
  return Object.fromEntries(
    inputs.map((input) => [
      input.name,
      Object.prototype.hasOwnProperty.call(priorValues, input.name)
        ? priorValues[input.name]
        : input.default ?? "",
    ]),
  );
}

const JSON_NUMBER_INPUT = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?$/;
const JSON_INTEGER_INPUT = /^-?(?:0|[1-9]\d*)$/;

export function workflowInputType(input: WorkflowInput): WorkflowInputType {
  if (input.type) return input.type;
  if (typeof input.default === "boolean") return "boolean";
  if (typeof input.default === "number") return Number.isInteger(input.default) ? "integer" : "number";
  return "string";
}

export function parseRunInputValue(input: WorkflowInput, raw: string): JsonScalar {
  const type = workflowInputType(input);
  if (type === "integer") return raw === "" || !JSON_INTEGER_INPUT.test(raw) ? raw : Number(raw);
  if (type === "number") return raw === "" || !JSON_NUMBER_INPUT.test(raw) ? raw : Number(raw);
  if (type === "boolean") return raw === "true";
  return raw;
}

export function planOrigins(plan: WorkflowPlan): string[] {
  return [
    ...new Set(
      plan.steps.flatMap((step) => {
        try {
          return [new URL(step.url).origin.toLocaleLowerCase()];
        } catch {
          return [];
        }
      }),
    ),
  ];
}

export function matchingConnections(plan: WorkflowPlan, connections: Connection[]): Connection[] {
  const origins = new Set(planOrigins(plan));
  return connections.filter((connection) => origins.has(connection.allowed_origin.toLocaleLowerCase()));
}

export function assertionSummary(assertions: AssertionResult[] | undefined): {
  passed: number;
  failed: number;
  total: number;
} {
  const rows = assertions ?? [];
  const passed = rows.filter((assertion) => assertion.passed).length;
  return { passed, failed: rows.length - passed, total: rows.length };
}

export function assertionLabel(path: string, operator: string, expected: unknown): string {
  const target = path.startsWith("$") ? path : `$.${path}`;
  if (operator === "exists") return `${target} exists`;
  const readable = operator.replaceAll("_", " ");
  return `${target} ${readable} ${JSON.stringify(expected)}`;
}

export function resultSummary(result: Record<string, unknown> | null): string {
  if (!result) return "No structured outcome";
  if (typeof result.message === "string") return result.message;
  const entries = Object.entries(result);
  if (!entries.length) return "Empty JSON object";
  return entries
    .slice(0, 2)
    .map(([key, value]) => `${key}: ${typeof value === "string" ? value : JSON.stringify(value)}`)
    .join(" · ");
}

export function sanitizedRunbookFilename(name: string): string {
  const stem = name
    .normalize("NFKD")
    .toLocaleLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80);
  return `${stem || "runbook"}.apiloom.json`;
}

export function downloadJson(value: unknown, filename: string): void {
  const url = URL.createObjectURL(new Blob([`${JSON.stringify(value, null, 2)}\n`], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

export function validateRunInputs(
  inputs: WorkflowInput[],
  values: Record<string, JsonScalar>,
): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const input of inputs) {
    const value = values[input.name];
    const missing = value === undefined || value === null || (typeof value === "string" && !value.trim());
    if (input.required && missing) {
      errors[input.name] = `${input.label || input.name} is required`;
      continue;
    }
    if (missing) continue;

    const type = workflowInputType(input);
    const validType =
      (type === "string" && typeof value === "string") ||
      (type === "boolean" && typeof value === "boolean") ||
      (type === "integer" && typeof value === "number" && Number.isInteger(value)) ||
      (type === "number" && typeof value === "number" && Number.isFinite(value));
    if (!validType) {
      errors[input.name] = `${input.label || input.name} must be ${type === "integer" ? "an integer" : type === "number" ? "a number" : `a ${type}`}`;
      continue;
    }
    if (input.enum?.length && !input.enum.some((candidate) => Object.is(candidate, value))) {
      errors[input.name] = `${input.label || input.name} must be one of the listed values`;
      continue;
    }
    if (typeof value === "number" && input.minimum != null && value < input.minimum) {
      errors[input.name] = `${input.label || input.name} must be at least ${input.minimum}`;
    } else if (typeof value === "number" && input.maximum != null && value > input.maximum) {
      errors[input.name] = `${input.label || input.name} must be at most ${input.maximum}`;
    } else if (typeof value === "string" && input.min_length != null && value.length < input.min_length) {
      errors[input.name] = `${input.label || input.name} must contain at least ${input.min_length} characters`;
    } else if (typeof value === "string" && input.max_length != null && value.length > input.max_length) {
      errors[input.name] = `${input.label || input.name} must contain at most ${input.max_length} characters`;
    } else if (typeof value === "string" && input.pattern) {
      try {
        if (!new RegExp(input.pattern).test(value)) errors[input.name] = `${input.label || input.name} has an invalid format`;
      } catch {
        errors[input.name] = `${input.label || input.name} has an invalid configured pattern`;
      }
    } else if (typeof value === "string" && input.format === "email" && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value)) {
      errors[input.name] = `${input.label || input.name} must be a valid email address`;
    } else if (typeof value === "string" && input.format === "uuid" && !/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value)) {
      errors[input.name] = `${input.label || input.name} must be a valid UUID`;
    } else if (typeof value === "string" && input.format === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
      errors[input.name] = `${input.label || input.name} must be a valid date`;
    } else if (typeof value === "string" && input.format === "date-time" && Number.isNaN(Date.parse(value))) {
      errors[input.name] = `${input.label || input.name} must be a valid date and time`;
    } else if (typeof value === "string" && input.format === "uri") {
      try {
        new URL(value);
      } catch {
        errors[input.name] = `${input.label || input.name} must be a valid URL`;
      }
    }
  }
  return errors;
}

export function filterRunbooks(runbooks: Runbook[], query: string, favoritesOnly: boolean): Runbook[] {
  const normalized = query.trim().toLocaleLowerCase();
  return runbooks.filter((runbook) => {
    if (favoritesOnly && !runbook.is_favorite) return false;
    if (!normalized) return true;
    return `${runbook.name} ${runbook.description}`.toLocaleLowerCase().includes(normalized);
  });
}
