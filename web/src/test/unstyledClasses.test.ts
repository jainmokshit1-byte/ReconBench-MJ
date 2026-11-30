import { describe, expect, it } from "vitest";

import css from "../styles.css?raw";

// Every class a component uses must have a style, so no section ever renders as bare, unstyled text.
const sources = import.meta.glob(["../**/*.tsx", "!../**/*.test.tsx"], { query: "?raw", import: "default", eager: true }) as Record<string, string>;

// Marker classes that are only hooks for tests or for a more specific selector, and dynamic prefixes.
const ALLOWED = new Set(["ai-providers-panel", "kpi-tile-card", "is-", "mapping-state-", "recon-status-"]);

function definedClasses(stylesheet: string): Set<string> {
  return new Set(Array.from(stylesheet.matchAll(/\.([a-zA-Z][\w-]*)/g), (match) => match[1] ?? ""));
}

function usedClasses(source: string): string[] {
  const names: string[] = [];
  for (const match of source.matchAll(/className=(?:"([^"]*)"|\{`([^`]*)`\})/g)) {
    const raw = (match[1] ?? match[2] ?? "").replace(/\$\{[^}]*\}/g, " ");
    names.push(...raw.split(/\s+/).filter((name) => /^[a-z][\w-]*$/.test(name)));
  }
  return names;
}

describe("stylesheet coverage", () => {
  it("styles every class name used by a component", () => {
    const defined = definedClasses(css);
    expect(defined.size).toBeGreaterThan(300); // the real stylesheet loaded, not a stub
    const missing = new Set<string>();
    for (const [file, source] of Object.entries(sources)) {
      for (const name of usedClasses(source)) {
        if (!defined.has(name) && !ALLOWED.has(name)) missing.add(`${name} (${file})`);
      }
    }
    expect([...missing].sort()).toEqual([]);
  });
});
