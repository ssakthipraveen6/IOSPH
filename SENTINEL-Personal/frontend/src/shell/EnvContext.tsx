import { createContext, useContext } from "react";

export const EnvContext = createContext<string>("staging");

export function useEnv(): string {
  return useContext(EnvContext);
}
