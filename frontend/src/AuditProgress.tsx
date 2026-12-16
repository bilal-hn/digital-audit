import { Icon, Status } from "./ui";

export function AuditProgress({ status, websiteName }: { status: "queued" | "running"; websiteName: string }) {
  const queued = status === "queued";
  return <section className="scan-panel" role="status" aria-live="polite">
    <div className="scan-copy"><span className="scan-eyebrow"><Status status={status} /> SITE AUDIT</span>
      <h2>{queued ? "Your audit is in the queue" : "Scanning your website"}</h2>
      <p>{queued ? "The audit worker will start shortly." : `Digital Audit is checking ${websiteName} against its crawl rules and request limits.`}</p>
      <div className={`scan-progress ${queued ? "scan-progress-queued" : ""}`} aria-hidden="true"><span /></div>
      <div className="scan-steps"><span><i />Page discovery</span><span><i />Technical and SEO checks</span><span><i />Results preparation</span></div>
    </div>
    <div className={`radar ${queued ? "radar-queued" : ""}`} aria-hidden="true"><div className="radar-grid"><span /><span /><span /><i /><b /><em /></div><div className="radar-center"><Icon name="activity" size={24} /></div></div>
  </section>;
}
