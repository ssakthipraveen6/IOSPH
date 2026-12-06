import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ServiceUnavailablePage } from "./ServiceUnavailablePage";

describe("ServiceUnavailablePage", () => {
  it("renders subsystem matrix and triggers retry", () => {
    const onRetry = vi.fn();
    render(<ServiceUnavailablePage onRetry={onRetry} />);

    expect(screen.getByText("Control plane is temporarily offline.")).toBeTruthy();
    expect(screen.getByText("Subsystem Impact Matrix")).toBeTruthy();
    expect(screen.getByText("SENTINEL API")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Retry connection" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});
