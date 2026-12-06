import { createContext } from "react";
import type { User } from "./useSession";

export const UserContext = createContext<User | null>(null);
