import { useEffect, useRef, useState, type CSSProperties } from "react";

function prefersReducedMotion() {
  return window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
}

export function AnimatedNumber({ value }: { value: number | null | undefined }) {
  const [displayed, setDisplayed] = useState(0);
  const previous = useRef<number | undefined>(undefined);

  useEffect(() => {
    if (value == null || !Number.isFinite(value)) {
      previous.current = undefined;
      setDisplayed(0);
      return;
    }
    const from = previous.current ?? 0;
    previous.current = value;
    const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (motionPreference.matches) {
      setDisplayed(value);
      return;
    }

    const start = performance.now();
    let frame = 0;
    setDisplayed(from);
    const tick = (now: number) => {
      const progress = Math.min(1, (now - start) / 850);
      const eased = 1 - Math.pow(1 - progress, 3);
      setDisplayed(from + (value - from) * eased);
      if (progress < 1) frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    const stopForReducedMotion = () => {
      if (!motionPreference.matches) return;
      cancelAnimationFrame(frame);
      setDisplayed(value);
    };
    motionPreference.addEventListener("change", stopForReducedMotion);
    return () => {
      cancelAnimationFrame(frame);
      motionPreference.removeEventListener("change", stopForReducedMotion);
    };
  }, [value]);

  const exactValue = value == null ? "—" : Math.round(value).toLocaleString();
  const visibleValue = value == null ? "—" : Math.round(displayed).toLocaleString();
  return <><span className="sr-only">{exactValue}</span><span aria-hidden="true">{visibleValue}</span></>;
}

export function ProgressMeter({ value, label, className = "" }: {
  value: number;
  label: string;
  className?: string;
}) {
  const progress = Math.max(0, Math.min(100, value));
  const [displayed, setDisplayed] = useState(0);

  useEffect(() => {
    if (prefersReducedMotion()) {
      setDisplayed(progress);
      return;
    }
    const frame = requestAnimationFrame(() => setDisplayed(progress));
    return () => cancelAnimationFrame(frame);
  }, [progress]);

  return <div className={`progress-meter ${className}`} role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={progress} aria-valuetext={`${progress} out of 100`}>
    <span style={{ "--meter-scale": displayed / 100 } as CSSProperties} />
  </div>;
}

export function LoadingSkeleton({ label, rows = 3, className = "" }: {
  label: string;
  rows?: number;
  className?: string;
}) {
  return <div className={`loading-skeleton ${className}`} role="status">
    <span className="sr-only">{label}</span>
    <span className="skeleton-line skeleton-title" aria-hidden="true" />
    {Array.from({ length: rows }, (_, index) => <span key={index} className="skeleton-line" aria-hidden="true" />)}
  </div>;
}
