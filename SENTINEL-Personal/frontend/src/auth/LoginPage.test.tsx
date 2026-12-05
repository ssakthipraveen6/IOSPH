import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { LoginPage } from "./LoginPage";

describe("LoginPage", () => {
  it("shows the refusal message for a user in no group", async () => {
    const user = userEvent.setup();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation((url: string) =>
        Promise.resolve(
          url.startsWith("/api/auth/methods")
            ? new Response(JSON.stringify({ password: true, sso: { enabled: false, label: null } }), { status: 200 })
            : new Response(JSON.stringify({ error: "You are not in a SENTINEL group." }), {
                status: 403,
                headers: { "Content-Type": "application/json" },
              })
        )
      )
    );

    render(<LoginPage onSignedIn={vi.fn()} />);
    await user.type(screen.getByLabelText("Username"), "nogroup");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("You are not in a SENTINEL group.")).toBeVisible();
  });

  it("offers SSO when the server has it on, and shows the SSO error", async () => {
    window.history.replaceState(null, "", "/apps?sso_error=You%20are%20not%20in%20a%20SENTINEL%20group.");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(() =>
        Promise.resolve(new Response(JSON.stringify({ password: true, sso: { enabled: true, label: "Sign in with Corp SSO" } }), { status: 200 }))
      )
    );
    render(<LoginPage onSignedIn={vi.fn()} />);
    const link = await screen.findByRole("link", { name: "Sign in with Corp SSO" });
    expect(link.getAttribute("href")).toBe("/api/auth/sso/start?next=%2Fapps");
    expect(screen.getByRole("alert")).toHaveTextContent("You are not in a SENTINEL group.");
    expect(window.location.search).toBe("");
  });
});
