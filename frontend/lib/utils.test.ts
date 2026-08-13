import { describe, expect, it } from "vitest";
import {
  countStepRetries,
  assertionSummary,
  matchingConnections,
  planOrigins,
  derivePlanRisk,
  deriveStepStatus,
  extractVariableReferences,
  filterRunbooks,
  initialRunInputValues,
  parseRunInputValue,
  validateRunInputs,
} from "@/lib/utils";
import type { AuditLog, Connection, ExecutionStep, Runbook, WorkflowInput, WorkflowPlan } from "@/lib/types";

const step: ExecutionStep = {
  id: "step-1",
  step_order: 1,
  method: "GET",
  url: "https://api.test/users/{{step_1.output.id}}",
  headers: {},
  payload: { id: "{{step_1.output.id}}", enabled: "{{step_1.output.enabled}}" },
  response_status: null,
  output_data: {},
};

describe("workflow presentation utilities", () => {
  it("derives live and terminal step status", () => {
    expect(deriveStepStatus(step, "RUNNING", 1)).toBe("RUNNING");
    expect(deriveStepStatus({ ...step, response_status: 200 }, "COMPLETED", 1)).toBe("COMPLETED");
    expect(
      deriveStepStatus({ ...step, output_data: { error: "boom" } }, "FAILED", 1),
    ).toBe("FAILED");
  });

  it("extracts unique variable references for inspector lineage", () => {
    expect(extractVariableReferences({ url: step.url, payload: step.payload })).toEqual([
      "{{step_1.output.id}}",
      "{{step_1.output.enabled}}",
    ]);
  });

  it("counts persisted retry warnings for one step", () => {
    const logs: AuditLog[] = [
      { id: "1", workflow_id: "w", step_id: "step-1", level: "WARN", message: "retry", timestamp: "2026-01-01" },
      { id: "2", workflow_id: "w", step_id: "step-1", level: "INFO", message: "done", timestamp: "2026-01-01" },
      { id: "3", workflow_id: "w", step_id: "other", level: "WARN", message: "retry", timestamp: "2026-01-01" },
    ];
    expect(countStepRetries("step-1", logs)).toBe(1);
  });
});

const inputs: WorkflowInput[] = [
  { name: "post_id", label: "Post ID", description: "Post to fetch", required: true, default: null, type: "integer" },
  { name: "include", label: "Include details", description: "", required: false, default: true, type: "boolean" },
];

const plan: WorkflowPlan = {
  inputs,
  steps: [
    {
      step_order: 1,
      description: "Read",
      method: "GET",
      url: "https://api.test/posts/{{input.post_id}}",
      headers: {},
      payload: {},
      depends_on: [],
    },
    {
      step_order: 2,
      description: "Update",
      method: "PATCH",
      url: "https://api.test/posts/{{input.post_id}}",
      headers: {},
      payload: { include: "{{input.include}}" },
      depends_on: [1],
    },
  ],
};

describe("runbook utilities", () => {
  it("derives method, domain, and mutation metadata", () => {
    expect(derivePlanRisk(plan)).toEqual({
      requires_confirmation: true,
      methods: ["GET", "PATCH"],
      domains: ["api.test"],
      mutating_steps: [2],
    });
  });

  it("applies defaults and reports required fields", () => {
    expect(initialRunInputValues(inputs)).toEqual({ post_id: "", include: true });
    expect(validateRunInputs(inputs, { post_id: "", include: true })).toEqual({
      post_id: "Post ID is required",
    });
    expect(validateRunInputs(inputs, { post_id: 2, include: false })).toEqual({});
    expect(initialRunInputValues(inputs, { post_id: 42, ignored: "nope" })).toEqual({ post_id: 42, include: true });
  });

  it("coerces values from explicit declarations without default-value inference", () => {
    const integer = inputs[0];
    expect(parseRunInputValue(integer, "3")).toBe(3);
    expect(parseRunInputValue(integer, "-1.5e2")).toBe("-1.5e2");
    expect(parseRunInputValue(integer, "001")).toBe("001");
    expect(parseRunInputValue(integer, "post-3")).toBe("post-3");
    expect(parseRunInputValue({ ...integer, type: "number" }, "-1.5e2")).toBe(-150);
    expect(parseRunInputValue({ ...integer, type: "string", default: 3 }, "4")).toBe("4");
    expect(parseRunInputValue({ ...integer, type: "boolean" }, "true")).toBe(true);
  });

  it("validates numeric, string, enum, and pattern constraints", () => {
    const constrained: WorkflowInput[] = [
      { name: "count", label: "Count", description: "", required: true, default: null, type: "integer", minimum: 2, maximum: 4 },
      { name: "code", label: "Code", description: "", required: true, default: null, type: "string", min_length: 3, max_length: 5, pattern: "^[A-Z]+$" },
      { name: "mode", label: "Mode", description: "", required: true, default: null, type: "string", enum: ["safe", "dry-run"] },
    ];
    expect(validateRunInputs(constrained, { count: 1, code: "ab", mode: "unsafe" })).toEqual({
      count: "Count must be at least 2",
      code: "Code must contain at least 3 characters",
      mode: "Mode must be one of the listed values",
    });
    expect(validateRunInputs(constrained, { count: 3, code: "ABCD", mode: "safe" })).toEqual({});
  });

  it("filters by name, description, and favorites", () => {
    const base: Runbook = {
      id: "1",
      name: "Post lookup",
      description: "Hydrate the author",
      source_prompt: "",
      plan,
      is_favorite: true,
      created_at: "2026-01-01",
      updated_at: "2026-01-01",
      input_count: 2,
      step_count: 2,
      methods: ["GET", "PATCH"],
      domains: ["api.test"],
      requires_confirmation: true,
      mutating_steps: [2],
      last_execution_status: null,
      last_executed_at: null,
    };
    const runbooks = [base, { ...base, id: "2", name: "Archive", description: "Clean records", is_favorite: false }];

    expect(filterRunbooks(runbooks, "AUTHOR", false).map((item) => item.id)).toEqual(["1"]);
    expect(filterRunbooks(runbooks, "", true).map((item) => item.id)).toEqual(["1"]);
  });

  it("matches connections only to exact plan origins", () => {
    const connections: Connection[] = [
      { id: "exact", name: "Exact", allowed_origin: "https://api.test", auth_type: "BEARER", header_name: null, created_at: "", updated_at: "" },
      { id: "port", name: "Port", allowed_origin: "https://api.test:8443", auth_type: "BEARER", header_name: null, created_at: "", updated_at: "" },
      { id: "subdomain", name: "Subdomain", allowed_origin: "https://other.api.test", auth_type: "BEARER", header_name: null, created_at: "", updated_at: "" },
    ];
    expect(planOrigins(plan)).toEqual(["https://api.test"]);
    expect(matchingConnections(plan, connections).map((connection) => connection.id)).toEqual(["exact"]);
  });

  it("summarizes passed and failed assertions", () => {
    expect(assertionSummary([
      { id: "a", assertion_order: 1, path: "$.id", operator: "exists", expected: null, actual: 1, passed: true, message: "ok", timestamp: "" },
      { id: "b", assertion_order: 2, path: "$.active", operator: "equals", expected: true, actual: false, passed: false, message: "failed", timestamp: "" },
    ])).toEqual({ passed: 1, failed: 1, total: 2 });
  });
});
