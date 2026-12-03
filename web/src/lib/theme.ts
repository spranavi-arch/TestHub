import type { Theme } from "../api/types";

const STORAGE_KEY = "testhub.theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");
let current: Theme = (localStorage.getItem(STORAGE_KEY) as Theme | null) ?? "system";

function paint() {
  const dark = current === "dark" || (current === "system" && media.matches);
  document.documentElement.classList.toggle("dark", dark);
}

media.addEventListener("change", paint);

export function applyTheme(theme: Theme) {
  current = theme;
  localStorage.setItem(STORAGE_KEY, theme);
  paint();
}

/** Called once at start-up, before the user profile loads, to avoid a flash. */
export function initTheme() {
  paint();
}
