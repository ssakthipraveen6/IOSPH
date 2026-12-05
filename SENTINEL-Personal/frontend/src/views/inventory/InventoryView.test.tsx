import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { InventoryView } from "./InventoryView";

describe("InventoryView hosts files", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the app's hosts/<app>.ini under its YAML", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/api/inventory/files")) {
        return new Response(
          JSON.stringify({ files: [{ app: "jenkins", file: "jenkins.yaml", error: null, hosts_file: "jenkins.ini", hosts_error: null }] }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/inventory/files/jenkins")) {
        return new Response(
          JSON.stringify({ app: "jenkins", content: "app: jenkins", hosts_file: "jenkins.ini", hosts_content: "[windows]\njnk-ctl-01" }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <MemoryRouter>
        <InventoryView />
      </MemoryRouter>,
    );
    fireEvent.click(await screen.findByRole("button", { name: /jenkins\.yaml/ }));
    expect(await screen.findByLabelText("Hosts file")).toHaveTextContent("jnk-ctl-01");
    expect(screen.getByText("hosts/jenkins.ini")).toBeInTheDocument();
  });
});
