import gsap from "gsap";

/** False when the person turned animations off in the user menu, and where matchMedia is missing (tests). */
export function motionAllowed(): boolean {
  return typeof window !== "undefined"
    && typeof window.matchMedia === "function"
    && document.documentElement.dataset["motion"] !== "reduce";
}

/** Page entrance: direct children rise and fade in, one after another. */
export function revealChildren(container: Element | null): void {
  if (!container || !motionAllowed()) return;
  const items = Array.from(container.children);
  if (!items.length) return;
  gsap.killTweensOf(items);
  const entrance = gsap.fromTo(items, { autoAlpha: 0, y: 10 }, {
    autoAlpha: 1,
    y: 0,
    duration: 0.6,
    ease: "expo.out",
    stagger: 0.04,
    clearProps: "opacity,visibility,transform",
  });
  const tweens: gsap.core.Tween[] = [entrance];
  // Cards inside grids cascade a moment later.
  const cards = container.querySelectorAll(".metric-card, .workflow-step, .exposure-row, .home-run-list li, .ingestion-zone-card, .assist-providers li, .recon-kpi, .health-card, .file-stat");
  if (cards.length) {
    tweens.push(gsap.fromTo(cards, { autoAlpha: 0, y: 8 }, { autoAlpha: 1, y: 0, duration: 0.55, ease: "expo.out", stagger: 0.025, delay: 0.08, clearProps: "opacity,visibility,transform" }));
  }
  // A throttled or background tab must never leave content invisible.
  window.setTimeout(() => { for (const tween of tweens) tween.progress(1); }, 1500);
}

export { gsap };
