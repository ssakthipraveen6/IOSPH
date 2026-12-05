// Company branding shown on every page.
// To use your logo: replace src/assets/brand/logo.svg (same name), or import your own
// file here instead (for example "../assets/brand/logo.png"), then rebuild the UI.
import logoUrl from "../assets/brand/logo.svg";

export const BRAND = {
  logoUrl,
  logoAlt: "Company logo",
  // Placeholders: change before go-live.
  company: "Your Company Name",
  licence: "Licensed for internal use only. Not for redistribution.",
  firstYear: 2026,
};

/** "2026" or "2026–2027" so the notice stays correct in later years. */
export function copyrightYears(now: Date = new Date()): string {
  const y = now.getFullYear();
  return y > BRAND.firstYear ? `${BRAND.firstYear}–${y}` : String(BRAND.firstYear);
}
