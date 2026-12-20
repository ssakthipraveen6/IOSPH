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

  it("lists CyberArk credentials with unknown expiry, rotation and mismatch flags", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () =>
      new Response(
        JSON.stringify({
          certificates: [],
          licences: [],
          credentials: [
            { app: "jenkins", credential: "svc-pass", kind: "password", source: "cyberark", owner_group: "devops", used_by: ["artifactory"], days_left: 5, rotation_ok: false },
            { app: "jenkins", credential: "web-cert", kind: "certificate", source: "cyberark_file", days_left: 40, mismatch: true },
            { app: "jenkins", credential: "api-token", kind: "token", source: "cyberark", days_left: null, expiry_unknown: true },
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
    expect(await screen.findByText("svc-pass")).toBeInTheDocument();
    expect(screen.getAllByText("CyberArk PVWA")).toHaveLength(2);
    expect(screen.getByText("CyberArk file")).toBeInTheDocument();
    expect(screen.getByText("artifactory")).toBeInTheDocument();
    expect(screen.getByText("rotation failed")).toBeInTheDocument();
    expect(screen.getByText("served cert differs")).toBeInTheDocument();
    expect(screen.getByText("unknown")).toBeInTheDocument();
  });
});
