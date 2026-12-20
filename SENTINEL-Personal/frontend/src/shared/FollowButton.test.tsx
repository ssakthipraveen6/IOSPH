import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FollowButton } from "./FollowButton";

function renderBtn(app = "jenkins") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <FollowButton app={app} />
    </QueryClientProvider>
  );
}

function mockApi(initial: { email: string | null; apps: string[] }) {
  let state = { ...initial };
  const puts: Array<{ email: string | null; apps: string[] }> = [];
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async (_input, init) => {
    if (init?.method === "PUT") {
      const body = JSON.parse(String(init.body)) as { email: string | null; apps: string[] };
      puts.push(body);
      state = body;
    }
    return new Response(JSON.stringify({ ...state, digest_at_utc: "03:00" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  return { spy, puts };
}

describe("FollowButton", () => {
  afterEach(() => vi.restoreAllMocks());

  it("asks for an email the first time, then saves the app", async () => {
    const { puts } = mockApi({ email: null, apps: [] });
    const user = userEvent.setup();
    renderBtn();
    const btn = await screen.findByRole("button", { name: "Follow" });
    await waitFor(() => expect(btn).not.toBeDisabled());
    await user.click(btn);
    await user.type(screen.getByLabelText("Digest email"), "team@example.com");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(puts).toEqual([{ email: "team@example.com", apps: ["jenkins"] }]));
    expect(await screen.findByRole("status")).toHaveTextContent("Daily digest at 03:00 UTC");
    expect(await screen.findByRole("button", { name: "Following ✓" })).toBeTruthy();
  });

  it("keeps the saved email and other apps; unfollow removes only this app", async () => {
    const { puts } = mockApi({ email: "team@example.com", apps: ["bitbucket", "jenkins"] });
    const user = userEvent.setup();
    renderBtn();
    await user.click(await screen.findByRole("button", { name: "Following ✓" }));
    await waitFor(() => expect(puts).toEqual([{ email: "team@example.com", apps: ["bitbucket"] }]));
    expect(screen.queryByLabelText("Digest email")).toBeNull();
  });

  it("shows the server error", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_i, init) =>
      init?.method === "PUT"
        ? new Response(JSON.stringify({ detail: "bad email" }), { status: 422 })
        : new Response(JSON.stringify({ email: "team@example.com", apps: [], digest_at_utc: "03:00" }), { status: 200 })
    );
    const user = userEvent.setup();
    renderBtn();
    const btn = await screen.findByRole("button", { name: "Follow" });
    await waitFor(() => expect(btn).not.toBeDisabled());
    await user.click(btn);
    expect(await screen.findByRole("alert")).toHaveTextContent("bad email");
  });
});
