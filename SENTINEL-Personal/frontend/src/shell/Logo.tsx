import { useState } from "react";
import { BRAND } from "./brand";

/** Company logo at the top left. Hidden (not a broken image) if the file is missing. */
export function Logo({ height = 28 }: { height?: number }) {
  const [failed, setFailed] = useState(false);
  if (failed) return null;
  return (
    <img
      src={BRAND.logoUrl}
      alt={BRAND.logoAlt}
      height={height}
      style={{ height, width: "auto", display: "block" }}
      onError={() => setFailed(true)}
    />
  );
}
