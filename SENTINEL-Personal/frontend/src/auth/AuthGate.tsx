import type { ReactNode } from "react";
import { LoginPage } from "./LoginPage";
import { ServiceUnavailablePage } from "./ServiceUnavailablePage";
import { UserContext } from "./UserContext";
import { useSession, type User } from "./useSession";

interface AuthGateProps {
  children: (ctx: { user: User; signOut: () => Promise<void> }) => ReactNode;
}

export function AuthGate({ children }: AuthGateProps) {
  const { user, status, signIn, signOut, retry } = useSession();

  if (status === "checking") {
    return (
      <div style={{ padding: 32, color: "var(--muted)" }}>Checking session…</div>
    );
  }

  if (status === "unavailable") {
    return <ServiceUnavailablePage onRetry={() => void retry()} />;
  }

  if (status === "signed-out" || !user) {
    return <LoginPage onSignedIn={() => {}} signInFn={signIn} />;
  }

  return (
    <UserContext.Provider value={user}>
      {children({ user, signOut })}
    </UserContext.Provider>
  );
}
