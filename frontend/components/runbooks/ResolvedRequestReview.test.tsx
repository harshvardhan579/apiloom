import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ResolvedRequestReview } from "@/components/runbooks/ResolvedRequestReview";
import type { ResolvedRunbookPreview } from "@/lib/types";

const preview: ResolvedRunbookPreview = {
  preview_token: "preview-1",
  plan_revision: "revision-1",
  input_digest: "digest-1",
  connection_versions: { connection: 2 },
  requires_confirmation: true,
  cross_origin_flows: [{
    from_step: 1,
    from_origin: "https://source.example",
    to_step: 2,
    to_origin: "http://dev.internal:8080",
    warning: "Data from one origin will be sent to another origin",
  }],
  steps: [{
    step_order: 2,
    method: "POST",
    origin: "http://dev.internal:8080",
    template_url: "http://dev.internal:8080/items/{{input.id}}?view={{input.view}}",
    resolved_url: "http://dev.internal:8080/items/hello%2Fworld?view=full%26raw",
    query: [{ name: "view", value: "full&raw" }],
    headers: { Authorization: "[REDACTED]", "X-Trace-Label": "ordinary-visible-label" },
    payload: { enabled: true, note: "ordinary-visible-payload" },
    value_sources: [{ token: "{{input.id}}", input: "id", context: "path" }],
    retry_policy: { safe_method: false, allow_mutation_retry: false, declared_idempotent: false, max_attempts: 3 },
    connection: { name: "Development API", origin: "http://dev.internal:8080", version: 2 },
    assertions: [{ path: "$.ok", operator: "equals", expected: true, description: "Request succeeded" }],
    administrator_private_exception: true,
  }],
};

describe("ResolvedRequestReview", () => {
  it("shows exact request data, preserves ordinary values, and identifies safety exceptions", () => {
    render(<ResolvedRequestReview preview={preview} />);

    expect(screen.getByRole("alert", { name: "" })).toHaveTextContent(/cross-origin data transfer/i);
    expect(screen.getByText(/administrator private-origin exception/i)).toBeInTheDocument();
    expect(screen.getByText(preview.steps[0].template_url)).toBeInTheDocument();
    expect(screen.getByText(preview.steps[0].resolved_url)).toBeInTheDocument();
    expect(screen.getByText(/\[REDACTED\]/)).toBeInTheDocument();
    expect(screen.getByText(/ordinary-visible-label/)).toBeInTheDocument();
    expect(screen.getByText(/ordinary-visible-payload/)).toBeInTheDocument();
    expect(screen.getByText(/no automatic retry/i)).toBeInTheDocument();
  });
});
