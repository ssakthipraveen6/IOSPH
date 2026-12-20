import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StatusPill } from "../shared/StatusPill";
import { AiUsagePanel } from "./apps/AiUsagePanel";
import { NetworkPathsTab } from "./apps/NetworkPathsTab";
import { DiagnosisEvidencePanel } from "./correlation/DiagnosisEvidencePanel";

function wrap(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>
  );
}

describe("Plan 19 UI components", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders all 7 canonical health states in StatusPill", () => {
    render(
      <>
        <StatusPill status="healthy" />
        <StatusPill status="degraded" />
        <StatusPill status="critical" />
        <StatusPill status="unreachable" />
        <StatusPill status="stale" />
        <StatusPill status="unknown" />
        <StatusPill status="maintenance" />
      </>
    );
    expect(screen.getByText("Healthy")).toBeTruthy();
    expect(screen.getByText("Degraded")).toBeTruthy();
    expect(screen.getByText("Critical")).toBeTruthy();
    expect(screen.getByText("Unreachable")).toBeTruthy();
    expect(screen.getByText("Stale")).toBeTruthy();
    expect(screen.getByText("Unknown")).toBeTruthy();
    expect(screen.getByText("Maintenance")).toBeTruthy();
  });

  it("renders NetworkPathsTab rows from API", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          app: "jenkins",
          paths: [
            {
              id: "auto:jenkins/win->artifactory/url:443",
              src: "jenkins/win",
              dst: "artifactory/url",
              host: "art.corp.local",
              port: 443,
              protocol: "https",
              source: "inventory",
              expect: "open",
              checks: ["dns", "tcp", "tls", "http"],
            },
          ],
        }),
        { status: 200 }
      )
    );
    wrap(<NetworkPathsTab appId="jenkins" />);
    expect(await screen.findByText("art.corp.local:443")).toBeTruthy();
    expect(screen.getByText("open")).toBeTruthy();
  });

  it("renders AiUsagePanel and DiagnosisEvidencePanel", () => {
    render(
      <>
        <AiUsagePanel metrics={{ requests: 120, tokensIn: 4000, tokensOut: 1000, rateLimited429: 2 }} />
        <DiagnosisEvidencePanel
          diagnosis={{
            confidence: "high",
            evidence: ["Artifactory p95 jumped 4x"],
            counterEvidence: ["Controller CPU normal"],
            dataGaps: ["DNS latency unavailable"],
          }}
        />
      </>
    );
    expect(screen.getByText("120")).toBeTruthy();
    expect(screen.getByText("price not set")).toBeTruthy();
    expect(screen.getByText("confidence: high")).toBeTruthy();
    expect(screen.getByText("Artifactory p95 jumped 4x")).toBeTruthy();
    expect(screen.getByText("Controller CPU normal")).toBeTruthy();
    expect(screen.getByText("DNS latency unavailable")).toBeTruthy();
  });
});
