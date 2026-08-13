import type {
  AuditLog,
  Connection,
  ConnectionCreate,
  ConnectionUpdate,
  HealthResponse,
  ReadinessResponse,
  Runbook,
  RunbookCreate,
  RunbookExecute,
  RunbookExecutionHistory,
  RunbookExport,
  RunbookPreview,
  ResolvedRunbookPreview,
  RunbookUpdate,
  Workflow,
  WorkflowSummary,
} from "@/lib/types";

const API_PREFIX = "/api/backend";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_PREFIX}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...init?.headers,
    },
    cache: "no-store",
  });

  if (!response.ok) {
    let detail = `Request failed with HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (Array.isArray(body.detail)) {
        detail = body.detail
          .map((entry) => {
            if (typeof entry === "string") return entry;
            if (entry && typeof entry === "object" && "msg" in entry) return String(entry.msg);
            return null;
          })
          .filter(Boolean)
          .join(" · ") || detail;
      }
    } catch {
      // Preserve the status-based fallback for non-JSON errors.
    }
    throw new ApiError(detail, response.status);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export const api = {
  health: () => request<HealthResponse>("/healthz"),
  readiness: () => request<ReadinessResponse>("/readiness"),
  listWorkflows: () => request<WorkflowSummary[]>("/api/v1/workflows"),
  createWorkflow: (prompt: string) =>
    request<Workflow>("/api/v1/workflows", {
      method: "POST",
      body: JSON.stringify({ prompt }),
    }),
  getWorkflow: (id: string) => request<Workflow>(`/api/v1/workflows/${id}`),
  getWorkflowLogs: (id: string) => request<AuditLog[]>(`/api/v1/workflows/${id}/logs`),
  cancelWorkflow: (id: string) =>
    request<Workflow>(`/api/v1/workflows/${id}/cancel`, { method: "POST" }),
  deleteWorkflow: (id: string) =>
    request<void>(`/api/v1/workflows/${id}`, { method: "DELETE" }),
  purgeWorkflowHistory: () =>
    request<{ deleted_workflows: number }>("/api/v1/workflows/purge", { method: "POST", body: "{}" }),
  listConnections: () => request<Connection[]>("/api/v1/connections"),
  createConnection: (body: ConnectionCreate) =>
    request<Connection>("/api/v1/connections", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateConnection: (id: string, body: ConnectionUpdate) =>
    request<Connection>(`/api/v1/connections/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteConnection: (id: string) =>
    request<void>(`/api/v1/connections/${id}`, { method: "DELETE" }),
  previewRunbook: (prompt: string) =>
    request<RunbookPreview>("/api/v1/runbooks/preview", {
      method: "POST",
      body: JSON.stringify({ prompt }),
    }),
  listRunbooks: () => request<Runbook[]>("/api/v1/runbooks"),
  getRunbook: (id: string) => request<Runbook>(`/api/v1/runbooks/${id}`),
  createRunbook: (body: RunbookCreate) =>
    request<Runbook>("/api/v1/runbooks", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  updateRunbook: (id: string, body: RunbookUpdate) =>
    request<Runbook>(`/api/v1/runbooks/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  deleteRunbook: (id: string) =>
    request<void>(`/api/v1/runbooks/${id}`, { method: "DELETE" }),
  executeRunbook: (id: string, body: RunbookExecute) =>
    request<Workflow>(`/api/v1/runbooks/${id}/execute`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  resolveRunbookPreview: (id: string, inputs: Record<string, import("@/lib/types").JsonScalar>) =>
    request<ResolvedRunbookPreview>(`/api/v1/runbooks/${id}/preview`, {
      method: "POST",
      body: JSON.stringify({ inputs }),
    }),
  listRunbookExecutions: (id: string, limit = 20) =>
    request<RunbookExecutionHistory[]>(`/api/v1/runbooks/${id}/executions?limit=${limit}`),
  exportRunbook: (id: string) =>
    request<RunbookExport>(`/api/v1/runbooks/${id}/export`),
};
