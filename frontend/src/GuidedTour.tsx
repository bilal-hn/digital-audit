import { useEffect, useRef, useState } from "react";
import { Icon } from "./ui";

const steps = [
  { title: "Your audit workspace", body: "Use the dashboard to see your websites and recent audit activity in one place." },
  { title: "Add a website", body: "Add a public website you own or have permission to audit. Digital Audit follows its robots.txt rules." },
  { title: "Run an audit", body: "Choose a website and start a scan. The worker checks pages within published crawl rules and shows coverage as it goes." },
  { title: "Review and share", body: "Open the findings for evidence, compare completed runs, and download a branded PDF report." },
];

const TOUR_KEY = "digital-audit-tour-hidden-v1";

export function shouldShowTour() {
  try {
    return localStorage.getItem(TOUR_KEY) !== "true";
  } catch {
    return false;
  }
}

export function GuidedTour({ onClose }: { onClose: () => void }) {
  const [step, setStep] = useState(0);
  const [dontShow, setDontShow] = useState(false);
  const dontShowRef = useRef(false);
  const closeButton = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    closeButton.current?.focus();
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        if (dontShowRef.current) {
          try {
            localStorage.setItem(TOUR_KEY, "true");
          } catch {
            // The tour remains usable if browser storage is unavailable.
          }
        }
        onClose();
        return;
      }
      if (event.key !== "Tab") return;
      const dialog = closeButton.current?.closest("[role='dialog']");
      const focusable = dialog?.querySelectorAll<HTMLElement>("button:not(:disabled), input:not(:disabled), a[href], [tabindex]:not([tabindex='-1'])");
      if (!focusable?.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    window.addEventListener("keydown", handleKey);
    return () => {
      window.removeEventListener("keydown", handleKey);
      previouslyFocused?.focus();
    };
  }, [onClose]);

  function finish() {
    if (dontShowRef.current) {
      try {
        localStorage.setItem(TOUR_KEY, "true");
      } catch {
        // The tour remains usable if browser storage is unavailable.
      }
    }
    onClose();
  }

  const current = steps[step];
  return <div className="tour-backdrop" role="presentation" onMouseDown={(event) => {
    if (event.target === event.currentTarget) finish();
  }}>
    <section className="tour-dialog" role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-body">
      <div className="tour-top"><span className="tour-icon"><Icon name="activity" size={22} /></span>
        <button ref={closeButton} className="icon-button" type="button" aria-label="Close walkthrough" onClick={finish}><Icon name="close" /></button>
      </div>
      <p className="tour-step">STEP {step + 1} OF {steps.length}</p>
      <h2 id="tour-title">{current.title}</h2>
      <p id="tour-body">{current.body}</p>
      <div className="tour-progress" aria-label={`Step ${step + 1} of ${steps.length}`}>
        {steps.map((item, index) => <span key={item.title} className={index === step ? "current" : index < step ? "done" : ""} />)}
      </div>
      <label className="tour-dismiss"><input type="checkbox" checked={dontShow} onChange={(event) => {
        dontShowRef.current = event.target.checked;
        setDontShow(event.target.checked);
      }} />Don’t show again</label>
      <div className="tour-actions">
        <button className="button secondary" type="button" onClick={finish}>Skip</button>
        <span />
        {step > 0 && <button className="button secondary" type="button" onClick={() => setStep((value) => value - 1)}>Back</button>}
        {step < steps.length - 1
          ? <button className="button primary" type="button" onClick={() => setStep((value) => value + 1)}>Next <Icon name="arrow" /></button>
          : <button className="button primary" type="button" onClick={finish}>Get started</button>}
      </div>
    </section>
  </div>;
}
