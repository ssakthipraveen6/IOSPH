import { useSearchParams } from "react-router-dom";

/**
 * Returns a setter for one URL query parameter. An empty value, or one of `defaults`
 * (for example "all"), removes the parameter so links stay short. History is replaced, not pushed.
 */
export function useSetSearchParam(defaults: readonly string[] = []): (key: string, value: string | null) => void {
  const [params, setParams] = useSearchParams();
  return (key: string, value: string | null) => {
    const next = new URLSearchParams(params);
    if (!value || defaults.includes(value)) next.delete(key);
    else next.set(key, value);
    setParams(next, { replace: true });
  };
}
