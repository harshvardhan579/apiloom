import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConnectionForm } from "@/components/connections/ConnectionForm";
import type { Connection } from "@/lib/types";

describe("ConnectionForm", () => {
  it("submits a password secret for creation, never repopulates it, and sends it on rotation only", () => {
    const onSubmit = vi.fn();
    const { rerender } = render(<ConnectionForm onSubmit={onSubmit} />);

    fireEvent.change(screen.getByLabelText("Connection name"), { target: { value: "JSONPlaceholder test" } });
    fireEvent.change(screen.getByLabelText("Allowed origin"), { target: { value: "https://jsonplaceholder.typicode.com" } });
    fireEvent.change(screen.getByLabelText("Authentication type"), { target: { value: "API_KEY" } });
    fireEvent.change(screen.getByLabelText("Header name"), { target: { value: "X-APILoom-Test" } });
    fireEvent.change(screen.getByLabelText("Secret"), { target: { value: "temporary-value" } });
    fireEvent.click(screen.getByRole("button", { name: "Encrypt and save" }));

    expect(onSubmit).toHaveBeenLastCalledWith(expect.objectContaining({
      auth_type: "API_KEY",
      header_name: "X-APILoom-Test",
      secret: "temporary-value",
    }));

    const connection: Connection = {
      id: "connection-1",
      name: "JSONPlaceholder test",
      allowed_origin: "https://jsonplaceholder.typicode.com",
      auth_type: "API_KEY",
      header_name: "X-APILoom-Test",
      created_at: "2026-08-11T00:00:00Z",
      updated_at: "2026-08-11T00:00:00Z",
    };
    rerender(<ConnectionForm connection={connection} onSubmit={onSubmit} />);

    const replacement = screen.getByLabelText("Replacement secret");
    expect(replacement).toHaveAttribute("type", "password");
    expect(replacement).toHaveValue("");
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
    expect(onSubmit.mock.calls.at(-1)?.[0]).not.toHaveProperty("secret");

    fireEvent.change(replacement, { target: { value: "rotated-value" } });
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
    expect(onSubmit).toHaveBeenLastCalledWith(expect.objectContaining({ secret: "rotated-value" }));

    rerender(<ConnectionForm connection={{ ...connection, id: "bearer", auth_type: "BEARER", header_name: null }} onSubmit={onSubmit} />);
    fireEvent.click(screen.getByRole("button", { name: "Save connection" }));
    expect(onSubmit.mock.calls.at(-1)?.[0]).not.toHaveProperty("header_name");
    expect(onSubmit.mock.calls.at(-1)?.[0]).not.toHaveProperty("secret");
  });
});
