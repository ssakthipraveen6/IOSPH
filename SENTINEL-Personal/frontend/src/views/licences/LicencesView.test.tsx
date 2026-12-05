import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LicencesView } from "./LicencesView";

describe("LicencesView", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders certificates and licences sorted by days left with status pills", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          certificates: [
            { host: "jnk-ctl-01", app: "jenkins", subject: "jenkins.corp", issuer: "Corp CA", expiry: "2026-12-05", days_left: 5 },
          ],
          licences: [
            { app: "artifactory", product: "JFrog Pro", expiry: "2026-12-20", days_left: 20, seats_used: 40, seats_total: 50 },
          ],
        }),
        { status: 200 }
      )
    );

    render(
      <MemoryRouter>
        <LicencesView />
      </MemoryRouter>
    );

    expect(await screen.findByText("jenkins.corp")).toBeInTheDocument();
    expect(screen.getByText("Critical")).toBeInTheDocument();
    expect(screen.getByText("JFrog Pro")).toBeInTheDocument();
    expect(screen.getByText("40 / 50")).toBeInTheDocument();
    expect(screen.getByText("Warning")).toBeInTheDocument();
  });

  it("renders empty states when no certificates or licences exist", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ certificates: [], licences: [] }), { status: 200 })
    );
    render(
      <MemoryRouter>
        <LicencesView />
      </MemoryRouter>
    );
    expect(await screen.findByText(/No TLS certificates/i)).toBeInTheDocument();
    expect(screen.getByText(/No software licences/i)).toBeInTheDocument();
  });
});
