import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { AssertionResults } from "@/components/workflows/AssertionResults";
import { OutcomeCard } from "@/components/workflows/OutcomeCard";

describe("workflow outcome and assertions", () => {
  it("presents structured success, concise failure, and pending/null outcomes", () => {
    const { rerender } = render(<OutcomeCard status="COMPLETED" result={{ post_id: 2, title: "Hello" }} workflowId="workflow-1" />);
    expect(screen.getByRole("heading", { name: "Run completed successfully" })).toBeInTheDocument();
    expect(screen.getByText("Hello")).toBeInTheDocument();

    rerender(<OutcomeCard status="FAILED" result={{ error: "assertion_failed", failed_step: 1, message: "Expected $.id to equal 2" }} workflowId="workflow-1" />);
    expect(screen.getByRole("heading", { name: "Run failed" })).toBeInTheDocument();
    expect(screen.getByText("Expected $.id to equal 2")).toBeInTheDocument();

    rerender(<OutcomeCard status="RUNNING" result={null} workflowId="workflow-1" />);
    expect(screen.getByRole("heading", { name: "Outcome pending" })).toBeInTheDocument();
  });

  it("renders passed and failed business assertion counts and details", () => {
    render(<AssertionResults assertions={[
      { id: "a", assertion_order: 1, path: "$.id", operator: "exists", expected: null, actual: 2, passed: true, message: "Value exists", timestamp: "" },
      { id: "b", assertion_order: 2, path: "$.status", operator: "equals", expected: "active", actual: "paused", passed: false, message: "Expected active", timestamp: "" },
    ]} />);
    expect(screen.getByText("1 passed")).toBeInTheDocument();
    expect(screen.getByText("1 failed")).toBeInTheDocument();
    expect(screen.getByText('$.status equals "active"')).toBeInTheDocument();
    expect(screen.getByText("Actual: \"paused\"")).toBeInTheDocument();
  });
});
