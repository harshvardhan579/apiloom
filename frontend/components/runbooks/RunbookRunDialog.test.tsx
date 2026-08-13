import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RunbookRunDialog } from "@/components/runbooks/RunbookRunDialog";
import type { Runbook } from "@/lib/types";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const runbook: Runbook = {
  id: "runbook-1",
  name: "Update post",
  description: "Update a post",
  source_prompt: "Update a post",
  plan: {
    inputs: [{ name: "post_id", label: "Post ID", description: "Post to update", required: true, default: null, type: "integer" }],
    steps: [{ step_order: 1, description: "Update", method: "PATCH", url: "https://api.test/posts/{{input.post_id}}", headers: {}, payload: {}, depends_on: [], assertions: [] }],
    output_mapping: {},
  },
  is_favorite: false,
  created_at: "",
  updated_at: "",
  input_count: 1,
  step_count: 1,
  methods: ["PATCH"],
  domains: ["api.test"],
  requires_confirmation: true,
  mutating_steps: [1],
  last_execution_status: null,
  last_executed_at: null,
  connections: [],
};

describe("RunbookRunDialog replay", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("prefills inputs, requires an exact preview, and invalidates confirmation on change", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      preview_token: "bound-preview",
      plan_revision: "revision-1",
      input_digest: "digest-1",
      connection_versions: {},
      warnings: [],
      steps: [{
        step_order: 1,
        description: "Update",
        method: "PATCH",
        origin: "https://api.test",
        template_url: "https://api.test/posts/{{input.post_id}}",
        resolved_url: "https://api.test/posts/42",
        query: {},
        headers: { Authorization: "••••••••" },
        payload: { title: "ordinary visible data" },
        value_sources: [{ target: "path", source: "input.post_id" }],
        retry_policy: { enabled: false, max_attempts: 1 },
        connection: { name: "Test", origin: "https://api.test" },
        destination: { allowed: true, administrator_exception: false },
        assertions: [],
        cross_origin_sources: [],
      }],
    }), { status: 200, headers: { "content-type": "application/json" } })));

    render(
      <QueryClientProvider client={new QueryClient()}>
        <RunbookRunDialog runbook={runbook} priorInputValues={{ post_id: 42 }} onOpenChange={vi.fn()} />
      </QueryClientProvider>,
    );

    expect(screen.getByLabelText(/Post ID/)).toHaveValue(42);
    expect(screen.queryByRole("checkbox", { name: /confirm this exact resolved mutation preview/i })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /review exact requests/i }));
    const confirmation = await screen.findByRole("checkbox", { name: /confirm this exact resolved mutation preview/i });
    expect(confirmation).not.toBeChecked();
    expect(screen.getByRole("button", { name: /run reviewed requests/i })).toBeDisabled();
    expect(screen.getByText(/ordinary visible data/)).toBeInTheDocument();
    expect(screen.getByText(/••••••••/)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Post ID/), { target: { value: "43" } });
    await waitFor(() => expect(screen.queryByRole("checkbox", { name: /confirm this exact resolved mutation preview/i })).not.toBeInTheDocument());
    expect(screen.getByLabelText(/Post ID/)).toHaveValue(43);
  });
});
