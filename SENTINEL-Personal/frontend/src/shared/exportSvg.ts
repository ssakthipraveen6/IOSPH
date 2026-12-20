/** Save an on-screen SVG (the dependency maps) as a PNG file, for incident tickets and reviews. */

const VAR_RE = /var\(\s*(--[\w-]+)\s*(?:,\s*((?:[^()]|\([^()]*\))*))?\)/;

/** Replace every `var(--name, fallback)` with its value; unknown names use the fallback (or ""). */
export function resolveCssVars(text: string, lookup: (name: string) => string): string {
  let out = text;
  for (let i = 0; i < 50 && VAR_RE.test(out); i++) {
    out = out.replace(VAR_RE, (_m, name: string, fallback?: string) => {
      const v = lookup(name).trim();
      return v || (fallback ?? "").trim();
    });
  }
  return out;
}

/** The SVG as standalone markup: CSS variables resolved, a solid background, fonts named. */
export function svgMarkup(svg: SVGSVGElement, lookup: (name: string) => string, background: string): string {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("font-family", "Segoe UI, Arial, sans-serif");
  const w = clone.getAttribute("width") ?? "800";
  const h = clone.getAttribute("height") ?? "600";
  const bg = document.createElementNS("http://www.w3.org/2000/svg", "rect");
  bg.setAttribute("x", "0");
  bg.setAttribute("y", "0");
  bg.setAttribute("width", w);
  bg.setAttribute("height", h);
  bg.setAttribute("fill", background);
  clone.insertBefore(bg, clone.firstChild);
  return resolveCssVars(new XMLSerializer().serializeToString(clone), lookup);
}

/** Draw the SVG on a canvas at 2x and download it as `<filename>.png`. */
export function exportSvgAsPng(svg: SVGSVGElement, filename: string): Promise<void> {
  const css = getComputedStyle(document.documentElement);
  const lookup = (name: string) => css.getPropertyValue(name);
  const background = resolveCssVars("var(--bg, #ffffff)", lookup) || "#ffffff";
  const markup = svgMarkup(svg, lookup, background);
  const width = Number(svg.getAttribute("width") ?? 800);
  const height = Number(svg.getAttribute("height") ?? 600);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      const canvas = document.createElement("canvas");
      canvas.width = width * 2;
      canvas.height = height * 2;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        reject(new Error("canvas not available"));
        return;
      }
      ctx.scale(2, 2);
      ctx.drawImage(img, 0, 0, width, height);
      canvas.toBlob((blob) => {
        if (!blob) {
          reject(new Error("could not make the PNG"));
          return;
        }
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${filename}.png`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 1000);
        resolve();
      }, "image/png");
    };
    img.onerror = () => reject(new Error("could not draw the map"));
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(markup)}`;
  });
}
