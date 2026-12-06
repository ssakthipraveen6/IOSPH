import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { SecurityView } from "./SecurityView";

vi.mock("../../shared/useApi", () => ({
  useApi: () => ({
    loading: false,
    error: null,
    data: {
      tiles: { hosts_scanned: 5, critical: 1, high: 2, eol_components: 1 },
      db_age_days: 1,
      db_stale_warning: null,
      by_app: [{ app: "demo-jenkins", critical: 1, high: 2, total: 3 }],
      eol: [{ app: "demo-jenkins" }],
      findings: [
        { severity: "CRITICAL", cve: "CVE-2025-0001", app: "demo-jenkins", host: "jnk-01", package: "openssl", installed: "1.1", fixed: "3.0" },
      ],
    },
  }),
}));

describe("SecurityView", () => {
  it("renders Findings and Per-app posture tabs", () => {
    render(
      <MemoryRouter initialEntries={["/security"]}>
        <SecurityView />
      </MemoryRouter>
    );
    expect(screen.getByText("Security & EOL")).toBeTruthy();
    expect(screen.getByText("CVE-2025-0001")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: "Per-app posture" }));
    expect(screen.getByText("Non-compliant")).toBeTruthy();
    expect(screen.getByText("demo-jenkins")).toBeTruthy();
  });
});
