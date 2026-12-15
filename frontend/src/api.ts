export type Session = { email: string; workspace: string };
export type Website = { id: string; name: string; url: string; archived: boolean; created_at: string };
export type RunStatus = "queued" | "running" | "complete" | "completed" | "partial" | "failed";
export type Audit = {
  id: string;
  website_id: string;
  status: RunStatus;
  created_at: string;
  finished_at?: string | null;
  score?: number | null;
  has_result?: boolean;
  error?: string | null;
};
export type Finding = {
  id: string;
  rule: string;
  category: string;
  severity: string;
  url: string;
  target?: string | null;
  message: string;
  observed_at?: string;
  evidence?: Record<string, unknown>;
};
type Rendering = { status?: string; suspected_dynamic_pages?: number; rendered_pages?: number };
export type Coverage = {
  checked: number;
  skipped: number;
  partial: boolean;
  reasons?: Record<string, number>;
  rendering?: Rendering | string;
};
export type Page = { url: string; status: number | string | null; title?: string; outcome?: string; response_ms?: number | null };
export type Recommendation = { finding_id: string; explanation: string; action: string };
export type Result = {
  findings: Finding[];
  pages: Page[];
  coverage: Coverage;
  rendering?: Rendering | string;
  score?: number | null;
  score_version?: string;
  category_scores?: Record<string, number | null>;
  assessment?: string;
  recommendations?: Recommendation[];
  recommendation_source?: string;
  recommendation_status?: string;
  pagespeed?: {
    status: string;
    strategy?: string;
    reason?: string;
    url?: string;
    performance_score?: number;
    metrics?: Record<string, number>;
    measured_at?: string;
  } | null;
};
export type AuditDetail = Audit & { website_name?: string; url?: string; result?: Result | null };
export type Comparison = {
  comparable: boolean;
  score_delta?: number | null;
  new: Finding[];
  newly_observed?: Finding[];
  recurring: Finding[];
  resolved: Finding[];
  unverified: Finding[];
  reason?: string | null;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: options.body ? { "Content-Type": "application/json", ...options.headers } : options.headers,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const detail = payload?.detail;
    const message = typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((item) => item.msg).filter(Boolean).join(". ")
        : "";
    throw new ApiError(response.status, message || `Request failed (${response.status}).`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export async function downloadReport(id: string) {
  const response = await fetch(`/api/audits/${encodeURIComponent(id)}/report.pdf`);
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new ApiError(response.status, typeof payload?.detail === "string" ? payload.detail : "The report is unavailable.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = response.headers.get("Content-Disposition")?.match(/filename="?([^";]+)"?/)?.[1] || `sm-digital-audit-${id}.pdf`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : "Something went wrong. Please try again.";
}

export const inProgress = (audit: Audit) => audit.status === "queued" || audit.status === "running";
export const hasResult = (audit: Audit) => audit.has_result ?? ["complete", "completed", "partial"].includes(audit.status);
export const websitePath = (id: string) => `/websites/${encodeURIComponent(id)}`;
export const auditPath = (id: string) => `/audits/${encodeURIComponent(id)}`;
export const statusText = (status: RunStatus) => ({ complete: "Complete", completed: "Complete", partial: "Partial", queued: "Queued", running: "Running", failed: "Failed" })[status];
const dateFormatter = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });
export const displayDate = (date: string | null | undefined) => date && !Number.isNaN(Date.parse(date)) ? dateFormatter.format(new Date(date)) : "—";
export const label = (text: string) => text.toLowerCase() === "seo" ? "SEO" : text.replace(/[_-]/g, " ").replace(/^./, (initial) => initial.toUpperCase());
export const newestFirst = (a: Audit, b: Audit) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id);

export function hostname(url: string) {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}
