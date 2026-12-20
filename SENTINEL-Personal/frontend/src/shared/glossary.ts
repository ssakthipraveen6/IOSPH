/** Short meanings for terms shown in tile titles (final plan F5 / W4). */
export const GLOSSARY: Record<string, string> = {
  SPOF: "Single point of failure: one shared item that many apps need. If it goes down, they all do.",
  VIP: "Virtual IP: the load balancer (Avi) address users connect to; it sends traffic to the pool servers.",
  PVC: "Persistent volume claim: storage a Kubernetes pod asks for.",
  p95: "95th percentile: 95 of every 100 requests were this fast or faster.",
  p99: "99th percentile: 99 of every 100 requests were this fast or faster.",
  MTTR: "Mean time to recover: average time from a problem starting to it being fixed.",
  MTTD: "Mean time to detect: average time from a problem starting to SENTINEL raising it.",
  SLO: "Service level objective: the target, for example 99.9% available over 30 days.",
  "burn rate": "How fast the error budget is being used. 1 means it runs out exactly at the end of the period.",
  "blast radius": "Everything that is affected when this item fails.",
  runway: "How long until a resource (disk, licence, quota) runs out at the current rate.",
};

export function termMeaning(term: string): string | undefined {
  return GLOSSARY[term] ?? GLOSSARY[term.toLowerCase()] ?? GLOSSARY[term.toUpperCase()];
}

/** Meanings of every glossary term found in a title, joined, or undefined when none. */
export function termsIn(text: string): string | undefined {
  const found: string[] = [];
  for (const [term, meaning] of Object.entries(GLOSSARY)) {
    const multi = term.includes(" ");
    const re = new RegExp(`(^|[^A-Za-z0-9])${term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}s?($|[^A-Za-z0-9])`, multi || term === "runway" ? "i" : "");
    if (re.test(text)) found.push(`${term}: ${meaning}`);
  }
  return found.length ? found.join("\n") : undefined;
}

/** Heading props: a tooltip with the meanings and a dotted underline, when the title has a term. */
export function termHeadingProps(text: string): { title?: string; style?: { textDecoration: string; textUnderlineOffset: number; cursor: string } } {
  const t = termsIn(text);
  return t ? { title: t, style: { textDecoration: "underline dotted", textUnderlineOffset: 3, cursor: "help" } } : {};
}
