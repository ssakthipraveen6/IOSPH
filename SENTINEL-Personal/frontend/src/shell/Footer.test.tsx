import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { copyrightYears } from "./brand";
import { Footer } from "./Footer";
import { Logo } from "./Logo";

describe("branding", () => {
  it("footer shows copyright and licence", () => {
    render(<Footer />);
    expect(screen.getByRole("contentinfo")).toHaveTextContent(/© 2026.*All rights reserved/);
    expect(screen.getByRole("contentinfo")).toHaveTextContent(/internal use only/);
  });

  it("copyright years grow after the first year", () => {
    expect(copyrightYears(new Date(2026, 5, 1))).toBe("2026");
    expect(copyrightYears(new Date(2028, 0, 1))).toBe("2026–2028");
  });

  it("logo renders with alt text", () => {
    render(<Logo />);
    expect(screen.getByAltText("Company logo")).toBeInTheDocument();
  });
});
