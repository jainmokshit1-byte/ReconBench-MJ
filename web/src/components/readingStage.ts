import { useEffect, useState } from "react";

/**
 * The server's one answer to "where is this document's reading?" (backend
 * `reading_state.py`). The web renders it and never works a status out from several flags.
 */
const LABELS: Record<string, string> = {
  waiting_for_ai: "Waiting for AI",
  reading_with_ai: "Reading with AI",
  ai_failed: "AI reading failed",
  needs_review: "Needs review",
  ready: "Ready",
};

const CLASSES: Record<string, string> = {
  waiting_for_ai: "status-chip status-progress",
  reading_with_ai: "status-chip status-progress",
  ai_failed: "status-chip status-danger",
  needs_review: "status-chip status-warning",
  ready: "status-chip status-success",
};

/** One AI call may take this long (the provider call's own time limit) before it is "slow". */
const SLOW_AFTER_MS = 300_000;

/** The AI reading is queued or running: the document is not finished. */
export function isAiPending(stage: string | null | undefined): boolean {
  return stage === "waiting_for_ai" || stage === "reading_with_ai";
}

export function stageLabel(stage: string): string {
  return LABELS[stage] ?? stage.replaceAll("_", " ");
}

export function stageClass(stage: string): string {
  return CLASSES[stage] ?? "status-chip";
}

function elapsedMs(since: string | null | undefined, now: number): number | null {
  if (!since) return null;
  const started = Date.parse(since);
  return Number.isNaN(started) ? null : Math.max(0, now - started);
}

/** "under a minute" / "4 min" since the stage began; null when the server sent no time. */
export function elapsedText(since: string | null | undefined, now: number): string | null {
  const elapsed = elapsedMs(since, now);
  if (elapsed === null) return null;
  const minutes = Math.floor(elapsed / 60_000);
  return minutes < 1 ? "under a minute" : `${minutes} min`;
}

/** The provider has had this reading for longer than one call should take. */
export function isSlow(stage: string | null | undefined, since: string | null | undefined, now: number): boolean {
  const elapsed = elapsedMs(since, now);
  return stage === "reading_with_ai" && elapsed !== null && elapsed > SLOW_AFTER_MS;
}

/** The current time, refreshed while `active` so an elapsed time on screen keeps moving. */
export function useNow(active: boolean, everyMs = 15_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    const timer = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(timer);
  }, [active, everyMs]);
  return now;
}
