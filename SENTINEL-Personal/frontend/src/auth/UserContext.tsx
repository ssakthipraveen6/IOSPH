import { createContext, useContext } from "react";
import type { User } from "./useSession";

export const UserContext = createContext<User | null>(null);

export function useCurrentUser(): User | null {
  return useContext(UserContext);
}
