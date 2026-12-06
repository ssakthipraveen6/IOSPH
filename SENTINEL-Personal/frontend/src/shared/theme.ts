export type ThemeMode = "light" | "dark";

export function getTheme(): ThemeMode {
  if (typeof document === "undefined") return "light";
  return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
}

export function toggleTheme(current?: ThemeMode): ThemeMode {
  const next: ThemeMode = (current ?? getTheme()) === "dark" ? "light" : "dark";
  if (typeof document !== "undefined") {
    document.documentElement.setAttribute("data-theme", next);
  }
  return next;
}
