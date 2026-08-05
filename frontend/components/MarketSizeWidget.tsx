"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { MarketEstimate } from "@/lib/types";
import styles from "./MarketSizeWidget.module.css";

interface Props {
  estimate: MarketEstimate;
}

const REDUCED_MOTION_QUERY = "(prefers-reduced-motion: reduce)";

function subscribeToReducedMotion(onChange: () => void) {
  if (typeof window === "undefined" || !window.matchMedia) return () => {};
  const mql = window.matchMedia(REDUCED_MOTION_QUERY);
  mql.addEventListener("change", onChange);
  return () => mql.removeEventListener("change", onChange);
}

/**
 * Tracks the OS "reduce motion" setting.
 *
 * useSyncExternalStore rather than useState+useEffect: it gives a defined
 * server snapshot (no hydration mismatch) and re-renders if the user changes
 * the preference while the page is open, without ever calling setState from an
 * effect body.
 */
function usePrefersReducedMotion(): boolean {
  return useSyncExternalStore(
    subscribeToReducedMotion,
    () => window.matchMedia?.(REDUCED_MOTION_QUERY).matches === true,
    () => false,
  );
}

function useCountUp(target: number, duration = 1500) {
  const reduceMotion = usePrefersReducedMotion();
  const [value, setValue] = useState(0);

  useEffect(() => {
    // A CSS media query cannot stop a requestAnimationFrame loop, so the
    // preference has to be honoured here too. Skip the animation entirely and
    // let the hook return `target` directly (below) — that avoids a synchronous
    // setState in the effect body, which triggers cascading renders.
    if (reduceMotion) return;

    // Track the RAF handle so we can cancel it if the component unmounts or
    // the target changes mid-animation. Without cleanup, React warns about
    // setting state on an unmounted component and we leak a pending frame.
    let rafId = 0;
    let cancelled = false;
    const startTime = performance.now();
    function update(now: number) {
      if (cancelled) return;
      const elapsed = now - startTime;
      const progress = Math.min(elapsed / duration, 1);
      // Ease out cubic
      const eased = 1 - Math.pow(1 - progress, 3);
      setValue(Math.floor(target * eased));
      if (progress < 1) {
        rafId = requestAnimationFrame(update);
      } else {
        setValue(target);
      }
    }
    rafId = requestAnimationFrame(update);
    return () => {
      cancelled = true;
      cancelAnimationFrame(rafId);
    };
  }, [target, duration, reduceMotion]);

  // Under reduced motion the animation never runs, so report the final figure
  // directly rather than the (permanently 0) animated state.
  return reduceMotion ? target : value;
}

function formatCurrency(num: number, currencyCode: string, symbol: string): string {
  const symbolMap: Record<string, string> = {
    "USD": "$",
    "INR": "₹",
    "GBP": "£",
    "EUR": "€"
  };
  const effectiveSymbol = symbol || symbolMap[currencyCode] || "$";
  
  if (currencyCode === "INR") {
    if (num >= 10_000_000) return `${effectiveSymbol}${(num / 10_000_000).toFixed(1)} Cr`;
    if (num >= 100_000) return `${effectiveSymbol}${(num / 100_000).toFixed(1)} L`;
    return `${effectiveSymbol}${num.toLocaleString("en-IN")}`;
  }
  
  if (num >= 1_000_000) return `${effectiveSymbol}${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 1_000) return `${effectiveSymbol}${(num / 1_000).toFixed(0)}K`;
  return `${effectiveSymbol}${num.toFixed(0)}`;
}

export default function MarketSizeWidget({ estimate }: Props) {
  const animatedTotal = useCountUp(Math.round(estimate.total_market_revenue));
  const animatedTop10 = useCountUp(Math.round(estimate.top10_revenue));

  const format = (n: number) => formatCurrency(n, estimate.currency, estimate.currency_symbol);

  return (
    <div className={`${styles.wrapper} animate-fade-in-up`}>
      <div className={styles.header}>
        <h3 className={styles.title}>
          <span aria-hidden="true">📊</span> Market Size Estimate
        </h3>
        <span className="badge badge-info">{estimate.category}</span>
      </div>

      {/* Big numbers */}
      <div className={styles.metrics}>
        <div className={styles.metric}>
          <span className={styles.metricValue}>{format(animatedTotal)}</span>
          <span className={styles.metricLabel}>Total Market / Month</span>
          <span className={styles.metricNote}>Estimated category revenue</span>
        </div>
        <div className={styles.metricDivider} />
        <div className={styles.metric}>
          <span className={styles.metricValue} style={{ color: "var(--accent-secondary)" }}>
            {format(animatedTop10)}
          </span>
          <span className={styles.metricLabel}>Top 10 Sellers / Month</span>
          {/* Deliberately not expressed as a % of total: the backend derives
              the total by extrapolating from the single best performer, not by
              scaling this sum, so the two are not a fixed ratio. */}
          <span className={styles.metricNote}>Modelled from supplied ASINs</span>
        </div>
      </div>

      {/* Products breakdown */}
      {estimate.products_breakdown.length > 0 && (
        <>
          <div className="divider" />
          <div className={styles.breakdown}>
            <p className={styles.breakdownTitle}>Top sellers by BSR:</p>
            <div className={styles.breakdownList}>
              {estimate.products_breakdown.slice(0, 5).map((p) => (
                <div key={p.asin} className={styles.breakdownRow}>
                  <div className={styles.breakdownLeft}>
                    <span className={styles.breakdownAsin}>{p.asin}</span>
                    <span className={styles.breakdownTitle2}>{p.title}</span>
                  </div>
                  <div className={styles.breakdownRight}>
                    <span className={styles.breakdownRevenue}>
                      {format(p.monthly_revenue)}/mo
                    </span>
                    <span className={styles.breakdownBsr}>BSR #{p.bsr?.toLocaleString()}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}

      <p className={styles.disclaimer}>
        Estimates based on BSR-to-sales modeling. Accuracy ±30% vs. commercial tools.
      </p>
    </div>
  );
}
