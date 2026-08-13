import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { WorkflowPlan } from "@/lib/types";

const plan: WorkflowPlan = {
  inputs: [
    { name: "post_id", label: "Post ID", description: "Post to fetch", required: true, default: null },
  ],
  steps: [
    {
      step_order: 1,
      description: "Fetch the post",
      method: "GET",
      url: "https://example.test/posts/{{input.post_id}}",
      headers: {},
      payload: {},
      depends_on: [],
    },
  ],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("APILoom API client", () => {
  it("normalizes workflow creation through the same-origin proxy", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ id: "workflow-1", status: "PENDING" }), {
        status: 202,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.createWorkflow("Run two steps");

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/api/v1/workflows",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ prompt: "Run two steps" }),
      }),
    );
  });

  it("surfaces FastAPI detail messages as typed errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ detail: "Workflow not found" }), {
          status: 404,
          headers: { "content-type": "application/json" },
        }),
      ),
    );

    await expect(api.getWorkflow("missing")).rejects.toMatchObject({
      name: "ApiError",
      message: "Workflow not found",
      status: 404,
    });
  });

  it("calls preview without sending an execution request", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ source_prompt: "Fetch a post", plan, risk: {} }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.previewRunbook("Fetch a post");

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/api/v1/runbooks/preview",
      expect.objectContaining({ method: "POST", body: JSON.stringify({ prompt: "Fetch a post" }) }),
    );
  });

  it("lists and reads saved runbooks", async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify([]), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.listRunbooks();
    await api.getRunbook("runbook-1");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/backend/api/v1/runbooks", expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/backend/api/v1/runbooks/runbook-1", expect.any(Object));
  });

  it("creates, updates, and executes runbooks using the canonical request bodies", async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify({ id: "result" }), {
        status: 202,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.createRunbook({
      name: "Post lookup",
      description: "Fetch a post",
      source_prompt: "Fetch a post",
      plan,
      is_favorite: false,
    });
    await api.updateRunbook("runbook-1", { is_favorite: true });
    await api.executeRunbook("runbook-1", { inputs: { post_id: 2 } });

    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/backend/api/v1/runbooks/runbook-1",
      expect.objectContaining({ method: "PATCH", body: JSON.stringify({ is_favorite: true }) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/backend/api/v1/runbooks/runbook-1/execute",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ inputs: { post_id: 2 } }),
      }),
    );
  });

  it("accepts the API's empty delete response", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(api.deleteRunbook("runbook-1")).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/backend/api/v1/runbooks/runbook-1",
      expect.objectContaining({ method: "DELETE" }),
    );
  });

  it("binds mutation execution to a resolved preview and exposes cancellation", async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify({ id: "workflow-1", status: "CANCELLING" }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.resolveRunbookPreview("runbook-1", { post_id: 4 });
    await api.executeRunbook("runbook-1", {
      inputs: { post_id: 4 },
      preview_token: "bound-preview-token",
    });
    await api.cancelWorkflow("workflow-1");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/backend/api/v1/runbooks/runbook-1/preview", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ inputs: { post_id: 4 } }),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/backend/api/v1/runbooks/runbook-1/execute", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ inputs: { post_id: 4 }, preview_token: "bound-preview-token" }),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/backend/api/v1/workflows/workflow-1/cancel", expect.objectContaining({ method: "POST" }));
  });

  it("sends connection secrets only for creation and deliberate rotation", async () => {
    const metadata = {
      id: "connection-1",
      name: "GitHub staging",
      allowed_origin: "https://api.github.com",
      auth_type: "BEARER",
      header_name: null,
      created_at: "2026-08-11T00:00:00Z",
      updated_at: "2026-08-11T00:00:00Z",
    };
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify(metadata), { status: 200, headers: { "content-type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const created = await api.createConnection({
      name: "GitHub staging",
      allowed_origin: "https://api.github.com",
      auth_type: "BEARER",
      header_name: null,
      secret: "create-only-secret",
    });
    await api.updateConnection("connection-1", { name: "GitHub production" });
    await api.updateConnection("connection-1", { secret: "rotated-secret" });

    expect(created).not.toHaveProperty("secret");
    expect(created).not.toHaveProperty("encrypted_secret");
    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/backend/api/v1/connections", expect.objectContaining({
      method: "POST",
      body: expect.stringContaining("create-only-secret"),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/backend/api/v1/connections/connection-1", expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ name: "GitHub production" }),
    }));
    expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/backend/api/v1/connections/connection-1", expect.objectContaining({
      method: "PATCH",
      body: JSON.stringify({ secret: "rotated-secret" }),
    }));
  });

  it("loads history and downloads definitions from connection-free export endpoints", async () => {
    const fetchMock = vi.fn().mockImplementation(async () =>
      new Response(JSON.stringify([]), { status: 200, headers: { "content-type": "application/json" } }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await api.listRunbookExecutions("runbook-1", 25);
    await api.exportRunbook("runbook-1");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/backend/api/v1/runbooks/runbook-1/executions?limit=25", expect.any(Object));
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/backend/api/v1/runbooks/runbook-1/export", expect.any(Object));
  });
});
