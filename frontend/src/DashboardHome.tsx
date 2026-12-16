import { displayDate, hasResult, hostname, newestFirst, type Audit, type Website } from "./api";
import { Empty, ErrorBanner, Icon, Status, type IconName } from "./ui";
import { AnimatedNumber, LoadingSkeleton, ProgressMeter } from "./Motion";
import "./dashboard.css";

type DashboardHomeProps = {
  websites: Website[];
  audits?: Audit[];
  issueCount?: number | null;
  issueLoading?: boolean;
  issueUnavailable?: boolean;
  auditError?: string;
  onRetryAudits?: () => void;
  onRetryIssueCount?: () => void;
  onOpenWebsite: (website: Website) => void;
  onOpenAudit: (audit: Audit) => void;
  onAddWebsite: () => void;
  onStartAudit: () => void;
  onViewWebsites: () => void;
};

function DashboardMetric({ name, value, icon, detail, unit, meter, retryAction }: {
  name: string;
  value?: number | null;
  icon: IconName;
  detail: string;
  unit?: string;
  meter?: number | null;
  retryAction?: () => void;
}) {
  return <div className="panel dashboard-metric">
    <div className="dashboard-metric-label"><span className="metric-icon"><Icon name={icon} size={18} /></span><dt>{name}</dt></div>
    <dd><strong><AnimatedNumber value={value} /></strong>{value != null && unit && <span>{unit}</span>}</dd>
    <dd className="dashboard-metric-detail">{detail}{retryAction && <button className="metric-retry" type="button" onClick={retryAction}>Retry</button>}</dd>
    {meter != null && <dd className="dashboard-metric-progress"><ProgressMeter className="dashboard-metric-meter" value={meter} label={`${name}: ${meter} out of 100`} /></dd>}
  </div>;
}

export function DashboardHome({
  websites, audits, issueCount, issueLoading, issueUnavailable, auditError, onRetryAudits, onRetryIssueCount, onOpenWebsite, onOpenAudit,
  onAddWebsite, onStartAudit, onViewWebsites,
}: DashboardHomeProps) {
  const activeWebsites = websites.filter((website) => !website.archived);
  const websitesById = new Map(websites.map((website) => [website.id, website]));
  const sortedAudits = [...(audits ?? [])].sort(newestFirst);
  const recentAudits = sortedAudits.slice(0, 6);
  const latestScored = sortedAudits.find((audit) => audit.score != null);
  const latestResult = sortedAudits.find(hasResult);
  const latestScoredWebsite = latestScored && websitesById.get(latestScored.website_id);
  const latestByWebsite = new Map<string, Audit>();
  for (const audit of sortedAudits) {
    if (!latestByWebsite.has(audit.website_id)) latestByWebsite.set(audit.website_id, audit);
  }
  const loading = audits === undefined && !auditError && websites.length > 0;
  const auditCount = audits?.length ?? (websites.length === 0 ? 0 : undefined);

  return <div className="dashboard-home">
    <header className="page-heading dashboard-intro">
      <div><h1>Dashboard</h1><p>Monitor website health and review audit activity across your workspace.</p></div>
      <div className="dashboard-actions">
        <button className="button secondary" type="button" onClick={onAddWebsite}><Icon name="plus" />Add website</button>
        <button className="button primary" type="button" data-tour="new-audit" onClick={onStartAudit}><Icon name="play" />New audit</button>
      </div>
    </header>

    <dl className="dashboard-metrics" aria-label="Workspace metrics" data-tour="dashboard-metrics">
      <DashboardMetric name="Active websites" icon="globe" value={activeWebsites.length} detail={`${websites.length - activeWebsites.length} archived`} />
      <DashboardMetric name="Audit runs" icon="activity" value={auditCount} detail={loading ? "Loading histories…" : auditCount === undefined ? "History unavailable" : "From recent website histories"} />
      <DashboardMetric name="Latest score" icon="layers" value={latestScored?.score} unit="/ 100" meter={latestScored?.score} detail={latestScoredWebsite?.name ?? (loading ? "Loading histories…" : "From the latest scored audit")} />
      <DashboardMetric name="Open issues" icon="alert" value={issueCount} detail={issueCount == null ? issueLoading || loading ? "Loading latest result…" : issueUnavailable || latestResult ? "Latest result unavailable" : "No completed result yet" : "From the latest audit result"} retryAction={issueUnavailable && latestResult ? onRetryIssueCount : undefined} />
    </dl>

    {auditError && <ErrorBanner message={auditError} retry={onRetryAudits} />}

    <div className="dashboard-panels">
      <section className="panel dashboard-panel dashboard-websites" aria-labelledby="dashboard-websites-heading" data-tour="dashboard-websites">
        <div className="section-heading">
          <h2 id="dashboard-websites-heading">Websites</h2>
          {activeWebsites.length > 0 && <button className="dashboard-link" type="button" onClick={onViewWebsites}>View all<Icon name="arrow" size={16} /></button>}
        </div>
        {activeWebsites.length ? <ul className="dashboard-site-list">
          {activeWebsites.slice(0, 5).map((website) => {
            const latest = latestByWebsite.get(website.id);
            return <li key={website.id}>
              <button className="dashboard-site" type="button" onClick={() => onOpenWebsite(website)}>
                <span className="site-icon"><Icon name="globe" size={19} /></span>
                <span className="dashboard-site-identity"><strong>{website.name}</strong><small>{hostname(website.url)}</small></span>
                {latest?.score != null && <span className="dashboard-site-score"><span className="sr-only">Latest audit score </span>{latest.score}<small>/ 100</small></span>}
                <Icon name="arrow" size={16} />
              </button>
            </li>;
          })}
        </ul> : <Empty title="Add your first website"><p>Register a website to track its scans and results.</p>
          <button type="button" className="button secondary compact" onClick={onAddWebsite}><Icon name="plus" size={16} />Add website</button>
        </Empty>}
      </section>

      <section className="panel dashboard-panel dashboard-activity" aria-labelledby="dashboard-activity-heading" data-tour="recent-audits">
        <div className="section-heading"><h2 id="dashboard-activity-heading">Recent audits</h2></div>
        {recentAudits.length ? <table className="dashboard-audit-table">
          <thead><tr><th scope="col">Website</th><th className="dashboard-audit-date" scope="col">Started</th><th scope="col">Status</th><th scope="col">Score</th></tr></thead>
          <tbody>{recentAudits.map((audit) => {
            const siteName = websitesById.get(audit.website_id)?.name ?? "Website";
            const started = displayDate(audit.created_at);
            return <tr key={audit.id}>
              <td><button type="button" className="text-action" aria-label={`Open audit for ${siteName}, ${started}`} onClick={() => onOpenAudit(audit)}>{siteName}</button><small className="dashboard-audit-date-inline">{started}</small></td>
              <td className="dashboard-audit-date">{started}</td>
              <td><Status status={audit.status} /></td>
              <td className="numeric">{audit.score ?? "—"}</td>
            </tr>;
          })}</tbody>
        </table> : loading ? <LoadingSkeleton className="dashboard-audit-skeleton" label="Loading recent audits…" rows={3} />
          : auditError ? <Empty title="Recent audits unavailable" icon="activity" />
          : <Empty title="No audits yet" icon="activity">
            <p>New runs and their results will appear here.</p>
            <button type="button" className="button secondary compact" onClick={onStartAudit}><Icon name="play" size={15} />New audit</button>
          </Empty>}
      </section>
    </div>
  </div>;
}
