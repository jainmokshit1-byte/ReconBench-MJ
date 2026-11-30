import { useEffect, useRef } from "react";

import { gsap, motionAllowed } from "../theme/motion";

/**
 * Shows `value` exactly as given. Whole-number counts count up from zero first;
 * anything else (money, percentages with decimals, text) is never recomputed, only shown.
 */
export function CountUp({ value }: { value: string }) {
  const ref = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node) return undefined;
    node.textContent = value;
    if (!/^\d{1,7}$/.test(value) || !motionAllowed()) return undefined;
    const target = Number.parseInt(value, 10);
    if (target === 0) return undefined;
    const counter = { n: 0 };
    const tween = gsap.to(counter, {
      n: target,
      duration: Math.min(1.2, 0.5 + target / 400),
      ease: "power2.out",
      onUpdate: () => { node.textContent = String(Math.round(counter.n)); },
      onComplete: () => { node.textContent = value; },
    });
    return () => { tween.kill(); node.textContent = value; };
  }, [value]);

  return <span ref={ref}>{value}</span>;
}
