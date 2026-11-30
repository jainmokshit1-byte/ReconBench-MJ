import { useCallback, useEffect, useState } from "react";
import { flushSync } from "react-dom";

export type ThemePreference = "system" | "light" | "dark";
export type ResolvedTheme = "light" | "dark";

const STORAGE_KEY = "rb-theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

function readPreference(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    return stored === "light" || stored === "dark" ? stored : "system";
  } catch {
    return "system";
  }
}

function systemTheme(): ResolvedTheme {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches ? "dark" : "light";
}

function apply(theme: ResolvedTheme): void {
  const root = document.documentElement;
  if (root.dataset["theme"] === theme) return;
  if (root.classList.contains("theme-fading")) { root.dataset["theme"] = theme; return; }
  // Switch every colour at once instead of letting each transition run separately.
  root.classList.add("theme-switching");
  root.dataset["theme"] = theme;
  window.requestAnimationFrame(() => window.requestAnimationFrame(() => root.classList.remove("theme-switching")));
}

/** Light / dark / system preference, stored per browser; index.html applies it before first paint. */
export function useTheme(): { preference: ThemePreference; resolved: ResolvedTheme; setPreference: (next: ThemePreference, origin?: { x: number; y: number }) => void } {
  const [preference, setPreferenceState] = useState<ThemePreference>(readPreference);
  const [system, setSystem] = useState<ResolvedTheme>(systemTheme);
  const resolved = preference === "system" ? system : preference;

  useEffect(() => {
    if (typeof window.matchMedia !== "function") return undefined;
    const query = window.matchMedia(DARK_QUERY);
    const onChange = () => setSystem(query.matches ? "dark" : "light");
    query.addEventListener("change", onChange);
    return () => query.removeEventListener("change", onChange);
  }, []);

  useEffect(() => { apply(resolved); }, [resolved]);

  const setPreference = useCallback((next: ThemePreference, origin?: { x: number; y: number }) => {
    try {
      if (next === "system") window.localStorage.removeItem(STORAGE_KEY);
      else window.localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Storage can be blocked; the choice still holds for this page.
    }
    const target: ResolvedTheme = next === "system" ? systemTheme() : next;
    const root = document.documentElement;
    const reduced = typeof window.matchMedia !== "function" || root.dataset["motion"] === "reduce";
    const doc = document as Document & { startViewTransition?: (update: () => void) => { ready: Promise<void> } };
    if (target === root.dataset["theme"] || reduced) { setPreferenceState(next); return; }
    if (!doc.startViewTransition) {
      // Fallback: a soft cross-fade of every colour.
      root.classList.add("theme-fading");
      setPreferenceState(next);
      window.setTimeout(() => root.classList.remove("theme-fading"), 650);
      return;
    }
    // Circular reveal of the new theme, growing out of the button that was pressed.
    const x = origin?.x ?? window.innerWidth - 60;
    const y = origin?.y ?? 34;
    const radius = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y));
    const transition = doc.startViewTransition(() => {
      flushSync(() => setPreferenceState(next));
      root.classList.add("theme-switching");
      root.dataset["theme"] = target;
      root.classList.remove("theme-switching");
    });
    void transition.ready.then(() => {
      root.animate(
        { clipPath: [`circle(0px at ${x}px ${y}px)`, `circle(${radius}px at ${x}px ${y}px)`] },
        { duration: 900, easing: "cubic-bezier(.32, .72, 0, 1)", pseudoElement: "::view-transition-new(root)" },
      );
    }).catch(() => undefined);
  }, []);

  return { preference, resolved, setPreference };
}
