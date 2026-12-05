/** A size count read from an app's own API, such as repositories or projects. */
export interface AppCount {
  key: string;
  label: string;
  value: number;
  updated_at?: string | null;
}

/** "812 repositories · 4 controllers". */
export function countsText(counts: AppCount[] | undefined): string {
  return (counts ?? []).map((c) => `${c.value.toLocaleString()} ${c.label.toLowerCase()}`).join(" · ");
}
