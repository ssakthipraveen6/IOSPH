/** Old view links keep their own query values (?app=, ?service=...); the target's own values win. */
export function keepQuery(target: string, search: string): string {
  const [path, query = ""] = target.split("?");
  const next = new URLSearchParams(query);
  new URLSearchParams(search).forEach((value, key) => {
    if (!next.has(key)) next.append(key, value);
  });
  const qs = next.toString();
  return qs ? `${path}?${qs}` : path;
}
