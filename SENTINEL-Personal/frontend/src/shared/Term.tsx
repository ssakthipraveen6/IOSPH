import type { ReactNode } from "react";
import { termMeaning } from "./glossary";

/** A term with a dotted underline; hover or focus shows what it means. Unknown terms show plain. */
export function Term({ term, children }: { term: string; children?: ReactNode }) {
  const meaning = termMeaning(term);
  if (!meaning) return <>{children ?? term}</>;
  return (
    <abbr
      title={meaning}
      tabIndex={0}
      style={{ textDecoration: "underline dotted", textUnderlineOffset: 2, cursor: "help" }}
    >
      {children ?? term}
    </abbr>
  );
}
