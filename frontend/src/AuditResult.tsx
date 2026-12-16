import { useEffect, useState, type ReactNode } from "react";
import {
  api, auditPath, displayDate, errorMessage, hasResult, label, newestFirst,
  type Audit, type AuditDetail, type Comparison, type Finding, type Result,
} from "./api";
import { Empty, ErrorBanner, Icon } from "./ui";
import { AnimatedNumber, ProgressMeter } from "./Motion";

const severityOrder = ["critical", "high", "medium", "low", "info"];
function severityRank(value: string) {
  const rank = severityOrder.indexOf(value);
  return rank < 0 ? severityOrder.length : rank;
}
const bySeverity = (first: Finding, second: Finding) => severityRank(first.severity) - severityRank(second.severity);

function evidenceValue(value: unknown) {
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return value == null ? "—" : JSON.stringify(value);
}

function ScoreRing({ score }: { score: number | null | undefined }) {
  const [fill, setFill] = useState(0);
  const target = Math.max(0, Math.min(100, score ?? 0));
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setFill(target);
      return;
    }
    const frame = requestAnimationFrame(() => setFill(target));
    return () => cancelAnimationFrame(frame);
  }, [target]);
  return <div className="score-ring" role="img" aria-label={score == null ? "Health score unavailable" : `Health score ${score} out of 100`}>
    <svg viewBox="0 0 100 100" aria-hidden="true" focusable="false">
      <circle className="score-track" cx="50" cy="50" r="44" />
      <circle className="score-value" cx="50" cy="50" r="44" style={{ strokeDashoffset: 276.46 * (1 - fill / 100) }} />
    </svg>
    <span><strong><AnimatedNumber value={score} /></strong><small>/ 100</small></span>
  </div>;
}

function AssessmentCopy({ text }: { text: string }) {
  const sentences = text.split(/(?<=[.!?])\s+/).filter(Boolean);
  return <div className="assessment-copy">{sentences.map((sentence, index) => <p key={index}>{sentence}</p>)}</div>;
}

function CategoryScore({ name, value }: { name: string; value: number | null }) {
  return <div className="category-score">
    <span>{label(name)}</span>
    <strong><AnimatedNumber value={value} /></strong>
    {value != null && <ProgressMeter value={value} label={`${label(name)} score: ${value} out of 100`} />}
  </div>;
}

function Evidence({ finding }: { finding: Finding }) {
  return <dl className="evidence">
    <div><dt>Source page</dt><dd>{finding.url || "—"}</dd></div>
    {finding.target && <div><dt>Target</dt><dd>{finding.target}</dd></div>}
    <div><dt>Rule</dt><dd>{label(finding.rule)}</dd></div>
    {finding.observed_at && <div><dt>Observed</dt><dd>{displayDate(finding.observed_at)}</dd></div>}
    {Object.entries(finding.evidence || {}).map(([name, value]) => <div key={name}><dt>{label(name)}</dt><dd>{evidenceValue(value)}</dd></div>)}
  </dl>;
}

function FindingList({ findings }: { findings: Finding[] }) {
  return <div className="finding-list">{[...findings].sort(bySeverity).map((finding) =>
    <details key={finding.id} className="finding">
      <summary>
        <span className={`severity severity-${finding.severity}`}>{label(finding.severity)}</span>
        <span className="finding-summary"><strong>{finding.message}</strong><small>{label(finding.category)}</small></span>
        <Icon name="arrow" size={17} />
      </summary>
      <Evidence finding={finding} />
    </details>
  )}</div>;
}

function FindingsPanel({ findings }: { findings: Finding[] }) {
  const [category, setCategory] = useState("");
  const [severity, setSeverity] = useState("");
  const categories = [...new Set(findings.map((finding) => finding.category))].sort();
  const severities = [...new Set(findings.map((finding) => finding.severity))].sort((first, second) => severityRank(first) - severityRank(second));
  const visible = findings.filter((finding) => (!category || finding.category === category) && (!severity || finding.severity === severity));
  return <section className="result-section">
    <div className="section-heading"><div><h3>Findings</h3><p>{visible.length} of {findings.length} findings</p></div>
      {findings.length > 0 && <div className="tools">
        <label className="sr-only" htmlFor="finding-category">Category</label>
        <select id="finding-category" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{categories.map((name) => <option key={name} value={name}>{label(name)}</option>)}</select>
        <label className="sr-only" htmlFor="finding-severity">Severity</label>
        <select id="finding-severity" value={severity} onChange={(event) => setSeverity(event.target.value)}><option value="">All severities</option>{severities.map((name) => <option key={name} value={name}>{label(name)}</option>)}</select>
      </div>}
    </div>
    {visible.length > 0 ? <FindingList findings={visible} /> : <Empty title={findings.length ? "No matching findings" : "No findings recorded"} icon="list" />}
  </section>;
}

function PagesPanel({ result }: { result: Result }) {
  const provider = result.pagespeed;
  const providerStatus = provider ? label(provider.status) : "Unavailable";
  const rendering = result.coverage.rendering ?? result.rendering;
  const renderingStatus = typeof rendering === "string" ? rendering : rendering?.status;
  const renderingCounts = typeof rendering === "object" ? rendering : undefined;
  return <section className="result-section">
    <div className="section-heading"><div><h3>Crawled pages</h3><p>{result.coverage.checked} checked · {result.coverage.skipped} skipped</p></div></div>
    {result.pages.length > 0 ? <div className="table-wrap"><table>
      <thead><tr><th scope="col">Page</th><th scope="col">HTTP status</th><th scope="col">Coverage outcome</th><th scope="col">Response</th></tr></thead>
      <tbody>{result.pages.map((page, index) => <tr key={`${page.url}:${index}`}>
        <td className="url-cell"><strong>{page.title || page.url}</strong>{page.title && <small>{page.url}</small>}</td>
        <td>{page.status ?? "—"}</td><td>{page.outcome ? label(page.outcome) : "—"}</td>
        <td>{page.response_ms == null ? "—" : `${Math.round(page.response_ms)} ms`}</td>
      </tr>)}</tbody>
    </table></div> : <Empty title="No page measurements recorded" icon="layers" />}
    {rendering && <div className="provider">
      <h3>Browser rendering</h3>
      {renderingStatus && <p>{label(renderingStatus)}</p>}
      {(renderingCounts?.suspected_dynamic_pages != null || renderingCounts?.rendered_pages != null) && <div className="provider-sample">
        <dl className="evidence">
          {renderingCounts.suspected_dynamic_pages != null && <div><dt>Suspected dynamic pages</dt><dd>{renderingCounts.suspected_dynamic_pages}</dd></div>}
          {renderingCounts.rendered_pages != null && <div><dt>Rendered pages</dt><dd>{renderingCounts.rendered_pages}</dd></div>}
        </dl>
      </div>}
    </div>}
    <div className="provider">
      <h3>PageSpeed Insights</h3>
      <p>{providerStatus}{typeof provider?.reason === "string" && ` · ${provider.reason}`}</p>
      {provider?.url && <div className="provider-sample">
        <strong>{provider.url}</strong>
        <small>{[provider.strategy && label(provider.strategy), provider.measured_at && displayDate(provider.measured_at)].filter(Boolean).join(" · ")}</small>
        <dl className="evidence">
          {provider.performance_score != null && <div><dt>Lighthouse performance</dt><dd>{provider.performance_score} / 100</dd></div>}
          {Object.entries(provider.metrics || {}).map(([metric, value]) => <div key={metric}>
            <dt>{label(metric.replace(/_ms$/, ""))}</dt><dd>{value}{metric.endsWith("_ms") ? " ms" : ""}</dd>
          </div>)}
        </dl>
      </div>}
    </div>
  </section>;
}

function RecommendationsPanel({ result }: { result: Result }) {
  const recommendations = result.recommendations || [];
  const source = result.recommendation_source === "openai" ? "OpenAI" : "Rule-based guidance";
  const status = result.recommendation_status;
  const findings = new Map(result.findings.map((finding) => [finding.id, finding]));
  return <section className="result-section">
    <div className="section-heading"><div><h3>Recommendations</h3>{result.recommendation_source && <p>{source}{status && status !== "available" && status !== "no_findings" && ` · AI ${label(status).toLowerCase()}`}</p>}</div></div>
    {recommendations.length ? <div className="recommendations">{recommendations.map((item) => {
      const finding = findings.get(item.finding_id);
      return <article key={item.finding_id}>
        {finding && <span className={`severity severity-${finding.severity}`}>{label(finding.severity)}</span>}
        <h4>{item.action}</h4><p>{item.explanation}</p>
        {finding && <details><summary>View supporting evidence</summary><Evidence finding={finding} /></details>}
      </article>;
    })}</div> : <Empty title="No recommendations recorded" icon="list" />}
  </section>;
}

function ComparePanel({ audit, audits, olderButton }: { audit: AuditDetail; audits: Audit[]; olderButton?: ReactNode }) {
  const candidates = audits.filter((run) => hasResult(run) && newestFirst(audit, run) < 0);
  const [baseline, setBaseline] = useState("");
  const [request, setRequest] = useState<{ id: string } | null>(null);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!request) return;
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setComparison(null);
    api<Comparison>(`${auditPath(audit.id)}/compare?baseline=${encodeURIComponent(request.id)}`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setComparison(result); })
      .catch((reason) => { if (!controller.signal.aborted) setError(errorMessage(reason)); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [audit.id, request]);

  const groups = comparison && [
    { title: "New", items: comparison.new },
    { title: "Newly observed", items: comparison.newly_observed || [] },
    { title: "Recurring", items: comparison.recurring },
    { title: "Resolved", items: comparison.resolved },
    { title: "Unverified", items: comparison.unverified },
  ];
  return <section className="result-section">
    <div className="section-heading"><div><h3>Compare audits</h3><p>Choose an earlier run from this website.</p></div></div>
    {candidates.length ? <form className="comparison-form" onSubmit={(event) => { event.preventDefault(); setRequest({ id: baseline }); }}>
      <label htmlFor="baseline">Baseline audit</label>
      <div className="tools"><select id="baseline" required value={baseline} onChange={(event) => {
        setBaseline(event.target.value);
        setRequest(null);
        setLoading(false);
        setComparison(null);
        setError("");
      }}><option value="">Select an audit</option>
        {candidates.map((run) => <option key={run.id} value={run.id}>{displayDate(run.created_at)} · {run.score ?? "Unscored"}</option>)}
      </select><button className="button secondary" disabled={!baseline || loading || request?.id === baseline && !error} type="submit"><Icon name="compare" />Compare</button></div>
    </form> : <Empty title="No earlier results to compare" icon="compare" />}
    {olderButton}
    {loading && <p role="status">Comparing audits…</p>}
    {error && <ErrorBanner message={error} retry={() => setRequest({ id: baseline })} />}
    {comparison && <div className="comparison-results">
      <div className="comparison-overview">
        <span><strong>{comparison.comparable ? "Comparable audits" : "Limited comparison"}</strong>
        <small>{comparison.reason || (!comparison.comparable ? "Run coverage or scoring settings limit which changes can be verified." : "Finding changes are based on both audit snapshots.")}</small></span>
        {comparison.comparable && comparison.score_delta != null && <strong className="comparison-delta">{comparison.score_delta > 0 ? "+" : ""}{comparison.score_delta} pts</strong>}
      </div>
      {groups?.map(({ title, items }) => <div className="comparison-group" key={title}><h4>{title} <span>{items.length}</span></h4>{items.length > 0 && <FindingList findings={items} />}</div>)}
    </div>}
  </section>;
}

export function AuditResult({ audit, audits, olderButton, initialTab }: { audit: AuditDetail; audits: Audit[]; olderButton?: ReactNode; initialTab?: string }) {
  const result = audit.result;
  const [tab, setTab] = useState(initialTab || "Findings");
  if (!result) return <Empty title="Results are unavailable" icon="activity" />;
  const score = result.score ?? audit.score;
  const categories = Object.entries(result.category_scores || {});
  return <>
    <div className="summary-grid">
      <section className="score-panel motion-copy">
        <ScoreRing score={score} />
        <div><h3>Health score</h3><p>{result.score_version ? `Scoring policy ${result.score_version}` : "Overall website health"}</p>
          <p><b>{result.coverage.checked}</b> checked · <b>{result.coverage.skipped}</b> skipped</p>
        </div>
      </section>
      <section className="assessment-panel motion-copy">
        <h3 className="reveal-copy">Assessment</h3><AssessmentCopy text={result.assessment || "No assessment recorded for this audit."} />
        {result.coverage.partial && <span className="coverage-note"><Icon name="alert" size={16} />Partial crawl coverage</span>}
        {Object.keys(result.coverage.reasons || {}).length > 0 && <details className="skip-reasons"><summary>Why pages were skipped</summary>
          <dl className="evidence">{Object.entries(result.coverage.reasons || {}).map(([reason, count]) => <div key={reason}><dt>{label(reason)}</dt><dd>{count}</dd></div>)}</dl>
        </details>}
        {categories.length > 0 && <div className="category-scores">{categories.map(([name, value]) =>
          <CategoryScore key={name} name={name} value={value} />
        )}</div>}
      </section>
    </div>
    <div className="panel audit-tabs">
      <nav className="tabs" aria-label="Audit result sections">
        {["Findings", "Pages", "Recommendations", ...(hasResult(audit) ? ["Compare"] : [])].map((name) => <button type="button" key={name} aria-pressed={tab === name} onClick={() => setTab(name)}>{name}</button>)}
      </nav>
      {tab === "Findings" && <FindingsPanel findings={result.findings} />}
      {tab === "Pages" && <PagesPanel result={result} />}
      {tab === "Recommendations" && <RecommendationsPanel result={result} />}
      {tab === "Compare" && <ComparePanel audit={audit} audits={audits} olderButton={olderButton} />}
    </div>
  </>;
}
