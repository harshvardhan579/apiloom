export type WorkflowStatus =
  | "PENDING"
  | "RUNNING"
  | "CANCELLING"
  | "CANCELLED"
  | "COMPLETED"
  | "FAILED"
  | "INTERRUPTED"
  | "UNKNOWN_OUTCOME";
export type AuditLevel = "INFO" | "WARN" | "ERROR";
export type StepStatus = "PENDING" | "RUNNING" | "COMPLETED" | "FAILED";

export type AssertionOperator =
  | "exists"
  | "equals"
  | "not_equals"
  | "contains"
  | "gt"
  | "gte"
  | "lt"
  | "lte";

export interface AssertionResult {
  id: string;
  assertion_order: number;
  path: string;
  operator: AssertionOperator | string;
  expected: unknown;
  actual: unknown;
  passed: boolean;
  message: string;
  timestamp: string;
}

export interface ExecutionStep {
  id: string;
  step_order: number;
  method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE" | string;
  url: string;
  headers: Record<string, unknown>;
  payload: Record<string, unknown>;
  response_status: number | null;
  output_data: Record<string, unknown>;
  assertions?: AssertionResult[];
}

export interface RunbookContext {
  runbook_id: string;
  runbook_name: string;
  input_values: Record<string, JsonScalar>;
}

export interface Workflow {
  id: string;
  user_prompt: string;
  status: WorkflowStatus;
  created_at: string;
  updated_at: string;
  steps: ExecutionStep[];
  result?: Record<string, unknown> | null;
  runbook_context?: RunbookContext | null;
  last_heartbeat_at?: string | null;
  cancellation_requested_at?: string | null;
  interrupted_reason?: string | null;
}

export interface WorkflowSummary {
  id: string;
  user_prompt: string;
  status: WorkflowStatus;
  created_at: string;
  updated_at: string;
  step_count: number;
}

export interface AuditLog {
  id: string;
  workflow_id: string;
  step_id: string | null;
  level: AuditLevel;
  message: string;
  timestamp: string;
}

export interface HealthResponse {
  status: "ok";
}

export interface ReadinessResponse {
  status: "ready" | "degraded" | "not_ready";
  checks: Record<string, boolean | string>;
  warnings: string[];
}

export type JsonScalar = string | number | boolean | null;
export type HttpMethod = "GET" | "HEAD" | "OPTIONS" | "POST" | "PUT" | "PATCH" | "DELETE";
export type WorkflowInputType = "string" | "integer" | "number" | "boolean";

export interface WorkflowInput {
  name: string;
  label: string;
  description: string;
  required: boolean;
  default: JsonScalar;
  type?: WorkflowInputType;
  enum?: JsonScalar[] | null;
  minimum?: number | null;
  maximum?: number | null;
  min_length?: number | null;
  max_length?: number | null;
  pattern?: string | null;
  format?: string | null;
}

export interface StepAssertion {
  path: string;
  operator: AssertionOperator;
  expected: unknown;
  description: string;
}

export interface PlannedStep {
  step_order: number;
  description: string;
  method: HttpMethod;
  url: string;
  headers: Record<string, string>;
  payload: Record<string, unknown>;
  depends_on: number[];
  assertions?: StepAssertion[];
  retry_policy?: RetryPolicy;
  allow_mutation_retry?: boolean;
  idempotent?: boolean;
}

export interface WorkflowPlan {
  inputs: WorkflowInput[];
  steps: PlannedStep[];
  output_mapping?: Record<string, unknown>;
}

export type ConnectionAuthType = "BEARER" | "API_KEY";

export interface Connection {
  id: string;
  name: string;
  allowed_origin: string;
  auth_type: ConnectionAuthType;
  header_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConnectionCreate {
  name: string;
  allowed_origin: string;
  auth_type: ConnectionAuthType;
  header_name: string | null;
  secret: string;
}

export interface ConnectionUpdate {
  name?: string;
  allowed_origin?: string;
  header_name?: string | null;
  secret?: string;
}

export interface RunbookRisk {
  requires_confirmation: boolean;
  methods: HttpMethod[];
  domains: string[];
  mutating_steps: number[];
}

export interface RunbookPreview {
  source_prompt: string;
  plan: WorkflowPlan;
  risk: RunbookRisk;
}

export interface Runbook {
  id: string;
  name: string;
  description: string;
  source_prompt: string;
  plan: WorkflowPlan;
  is_favorite: boolean;
  created_at: string;
  updated_at: string;
  input_count: number;
  step_count: number;
  methods: HttpMethod[];
  domains: string[];
  requires_confirmation: boolean;
  mutating_steps: number[];
  last_execution_status: WorkflowStatus | null;
  last_executed_at: string | null;
  connections?: Connection[];
}

export interface RunbookCreate {
  name: string;
  description: string;
  source_prompt: string;
  plan: WorkflowPlan;
  is_favorite: boolean;
  connection_ids?: string[];
}

export interface RunbookUpdate {
  name?: string;
  description?: string;
  is_favorite?: boolean;
  connection_ids?: string[];
}

export interface RunbookExecute {
  inputs: Record<string, JsonScalar>;
  preview_token?: string;
}

export interface RetryPolicy {
  enabled?: boolean;
  max_attempts: number;
  retryable_statuses?: number[];
  idempotency_strategy?: string | null;
  explanation?: string;
  safe_method?: boolean;
  allow_mutation_retry?: boolean;
  declared_idempotent?: boolean;
}

export interface PreviewValueSource {
  target?: string;
  source?: string;
  token?: string;
  input?: string;
  context?: string;
  masked?: boolean;
}

export interface ResolvedRequestStep {
  step_order: number;
  description?: string;
  method: HttpMethod;
  origin: string;
  template_url: string;
  resolved_url: string;
  query: Array<{ name: string; value: string }> | Record<string, JsonScalar | JsonScalar[]>;
  headers: Record<string, string>;
  payload: unknown;
  value_sources: PreviewValueSource[];
  retry_policy: RetryPolicy;
  connection: { name: string; origin: string; version?: string | number } | null;
  destination?: {
    allowed: boolean;
    administrator_exception: boolean;
    reason?: string;
  };
  assertions: StepAssertion[];
  cross_origin_sources?: string[];
  administrator_private_exception?: boolean;
}

export interface CrossOriginFlow {
  from_step: number;
  from_origin: string;
  to_step: number;
  to_origin: string;
  warning: string;
}

export interface ResolvedRunbookPreview {
  preview_token: string;
  plan_revision: string;
  input_digest: string;
  connection_versions: Record<string, string | number>;
  requires_confirmation?: boolean;
  expires_at?: string;
  steps: ResolvedRequestStep[];
  warnings?: string[];
  cross_origin_flows?: CrossOriginFlow[];
}

export interface RunbookExecutionHistory {
  workflow_id: string;
  status: WorkflowStatus;
  input_values: Record<string, JsonScalar>;
  created_at: string;
  updated_at: string;
  duration_ms: number | null;
  step_count: number;
  result: Record<string, unknown> | null;
}

export interface RunbookExport {
  schema_version: 1;
  name: string;
  description: string;
  source_prompt: string;
  plan: WorkflowPlan;
}
