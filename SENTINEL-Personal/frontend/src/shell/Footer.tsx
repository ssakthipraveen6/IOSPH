import { BRAND, copyrightYears } from "./brand";

/** Copyright and licence notice at the bottom of every page. */
export function Footer() {
  return (
    <footer
      role="contentinfo"
      style={{
        borderTop: "1px solid var(--line)",
        background: "var(--panel)",
        color: "var(--muted)",
        fontSize: 11,
        padding: "6px 16px",
        display: "flex",
        flexWrap: "wrap",
        gap: "4px 16px",
        justifyContent: "space-between",
      }}
    >
      <span>
        © {copyrightYears()} {BRAND.company}. All rights reserved.
      </span>
      <span>SENTINEL · {BRAND.licence}</span>
    </footer>
  );
}
