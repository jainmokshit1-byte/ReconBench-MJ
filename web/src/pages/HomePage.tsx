import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, Check, CircleCheck, Clock3, FileInput, FileText, GitMerge, ListChecks, PackageCheck, RefreshCw, ShieldAlert, TriangleAlert, Unlink } from "lucide-react";
import { Link } from "react-router";

import { getReconciliationKpis, getWorkflowStatus, listRecentReconciliationRuns } from "../api/reconciliation";
import type { RunSummary, WorkflowStatus, WorkflowStep, WorkflowStepKey } from "../api/reconciliation";
import { AiAssistCard } from "../components/AiAssistCard";
import { CountUp } from "../components/CountUp";
import { PageHeader } from "../components/PageHeader";
import { usePeriod } from "../contexts/usePeriod";

type Kpis = Record<string, unknown>;

function periodBounds(period: string): { from: string; to: string } {
  const year = Number(period.slice(0, 4));
  const month = Number(period.slice(5, 7));
  const lastDay = new Date(year, month, 0).getDate();
  return { from: `${period}-01`, to: `${period}-${String(lastDay).padStart(2, "0")}` };
}

function display(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  return typeof value === "string" || typeof value === "number" ? String(value) : "—";
}

function money(value: unknown): string {
  return value === null || value === undefined ? "—" : `₹ ${String(value)}`;
}

function statusLabel(status: string): string {
  return status.replaceAll("_", " ");
}

function plural(count: number | undefined, noun: string): string {
  const value = count ?? 0;
  return `${value} ${noun}${value === 1 ? "" : "s"}`;
}

// What a step still needs; the server decides completion (decision G-12).
function stepDetail(step: WorkflowStep | undefined): string {
  if (!step) return "";
  if (step.complete) return "Done";
  switch (step.key) {
    case "ingest":
      return step.files_in_progress ? `${plural(step.files_in_progress, "file")} still parsing` : "No parsed documents yet";
    case "map":
      return step.unassigned_documents || step.suggested_links
        ? [step.unassigned_documents ? `${step.unassigned_documents} unassigned` : "", step.suggested_links ? plural(step.suggested_links, "suggested link") : ""].filter(Boolean).join(" · ")
        : "Waiting for documents";
    case "reconcile":
      return step.stale_cases ? `${plural(step.stale_cases, "stale case")} — re-run` : "No run for this period";
    case "export":
      return "No workbook from the latest run";
  }
}

const STEPS: Array<{ key: WorkflowStepKey; label: string; path: string; icon: typeof FileInput }> = [
  { key: "ingest", label: "Ingest files", path: "/ingestion", icon: FileInput },
  { key: "map", label: "Confirm mapping", path: "/mapping", icon: GitMerge },
  { key: "reconcile", label: "Review results", path: "/reconciliation", icon: ListChecks },
  { key: "export", label: "Export workbook", path: "/reconciliation", icon: Check },
];

function runPath(runId: string | null): string {
  return runId ? `/reconciliation?run_id=${encodeURIComponent(runId)}` : "/reconciliation";
}

function nextAction(workflow: WorkflowStatus | null): { path: string; label: string } {
  if (!workflow) return { path: "/ingestion", label: "Upload documents" };
  if (workflow.active_run_id) return { path: runPath(workflow.active_run_id), label: "View run progress" };
  switch (workflow.next_step) {
    case "ingest":
      return { path: "/ingestion", label: workflow.steps[0]?.files_in_progress ? "View parsing progress" : "Upload documents" };
    case "map":
      return { path: "/mapping", label: "Review vendor mapping" };
    case "reconcile":
      return { path: "/reconciliation", label: "Run reconciliation" };
    case "export":
      return { path: runPath(workflow.run_id), label: "Export workbook" };
    default:
      return { path: runPath(workflow.run_id), label: "Review results" };
  }
}

export function HomePage() {
  const { period } = usePeriod();
  const [kpis, setKpis] = useState<Kpis | null>(null);
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [workflow, setWorkflow] = useState<WorkflowStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const bounds = useMemo(() => periodBounds(period), [period]);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    void Promise.all([
      getReconciliationKpis(bounds.from, bounds.to),
      listRecentReconciliationRuns(),
      getWorkflowStatus(bounds.from, bounds.to),
    ]).then(([nextKpis, nextRuns, nextWorkflow]) => {
      setKpis(nextKpis);
      setRuns(nextRuns.slice(0, 5));
      setWorkflow(nextWorkflow);
    }).catch((cause: unknown) => {
      setError(cause instanceof Error ? cause.message : "Workspace summary could not be loaded.");
    }).finally(() => setLoading(false));
  }, [bounds.from, bounds.to]);

  useEffect(() => {
    const timer = window.setTimeout(refresh, 0);
    return () => window.clearTimeout(timer);
  }, [refresh]);

  const activeRun = workflow?.active_run_id ?? null;
  const { path: nextPath, label: nextLabel } = nextAction(workflow);
  const stepsByKey = new Map((workflow?.steps ?? []).map((step) => [step.key, step]));
  const matchedRaw = kpis?.["matched_pct"];
  const matchedShare = typeof matchedRaw === "number" || typeof matchedRaw === "string" ? Math.max(0, Math.min(100, Number(matchedRaw))) : null;
  const metrics: Array<{ label: string; value: unknown; suffix?: string; tone: string; icon: typeof FileInput; sub: string }> = [
    { label: "Invoices", value: kpis?.["invoice_count"], tone: "violet", icon: FileText, sub: "In this invoice-date period" },
    { label: "Matched", value: matchedRaw, suffix: "%", tone: "green", icon: CircleCheck, sub: "Matched + matched with flags" },
    { label: "Pending", value: kpis?.["pending_count"], tone: "blue", icon: Clock3, sub: "Waiting for evidence or review" },
    { label: "Exceptions", value: kpis?.["exception_count"], tone: "red", icon: TriangleAlert, sub: "Need a person's decision" },
  ];
  const exposure: Array<[string, unknown, typeof FileInput]> = [
    ["Unlinked invoices", kpis?.["unlinked_count"], Unlink],
    ["At-risk value", money(kpis?.["at_risk_total"]), ShieldAlert],
    ["Goods received, not invoiced", money(kpis?.["grni_total"]), PackageCheck],
  ];
  const badge = activeRun ? { text: "Reconciliation running", cls: " is-live" } : workflow?.next_step === null ? { text: "All steps complete", cls: " is-done" } : { text: "Ready when you are", cls: "" };

  return (
    <>
      <PageHeader
        eyebrow={`Overview · ${periodName(period)}`}
        title="ReconBench Home"
        description="Where this period's close stands, and the next step to take. Totals come from the shared server KPI query."
        action={<>
          <button className="button" type="button" disabled={loading} onClick={refresh} aria-label="Refresh summary"><RefreshCw size={15} aria-hidden="true" /> Refresh</button>
          <Link className="button button-primary" to={nextPath}>{nextLabel} <ArrowRight size={15} /></Link>
        </>}
      />

      {error ? <div className="inline-error" role="alert">{error} <button className="button" type="button" onClick={refresh}>Retry</button></div> : null}

      <section className="metric-strip" aria-label="Period summary">
        {metrics.map(({ label, value, suffix, tone, icon: Icon, sub }) => (
          <article className="metric-card kpi-tile-card" data-tone={tone} key={label}>
            <div className="metric-card-head"><span className="metric-label">{label}</span><span className="metric-icon"><Icon size={16} aria-hidden="true" /></span></div>
            <div>
              <div className="metric-value">{loading && !kpis ? "…" : display(value) === "—" ? "—" : <><CountUp value={display(value)} />{suffix ? <small>{suffix}</small> : null}</>}</div>
              <div className="metric-sub">{sub}</div>
            </div>
            {label === "Matched" && matchedShare !== null && !Number.isNaN(matchedShare) ? (
              <svg className="metric-ring" viewBox="0 0 54 54" aria-hidden="true"><circle className="track" cx="27" cy="27" r="22" /><circle className="fill" cx="27" cy="27" r="22" pathLength="100" strokeDasharray={`${matchedShare} 100`} /></svg>
            ) : null}
          </article>
        ))}
      </section>

      <section className="home-grid" aria-label="Workspace setup">
        <div className="panel tracker-panel">
          <div className="panel-heading"><div><div className="panel-kicker">Your workflow</div><h2>Four steps to a clear close</h2></div><span className={`quiet-badge${badge.cls}`}>{badge.text}</span></div>
          <ol className="workflow-steps" aria-label="Workflow progress">
            {STEPS.map(({ key, label, path, icon: Icon }, index) => {
              const step = stepsByKey.get(key);
              const state = step?.complete ? "complete" : workflow?.next_step === key ? "current" : "upcoming";
              const to = key === "export" || key === "reconcile" ? runPath(workflow?.run_id ?? null) : path;
              return <li className="workflow-step-item" key={key}><Link className={`workflow-step ${state}`} to={to} aria-current={state === "current" ? "step" : undefined}><span className="step-top"><span className="step-icon">{state === "complete" ? <CircleCheck size={18} aria-hidden="true" /> : <Icon size={18} aria-hidden="true" />}</span><span className="step-number">{String(index + 1).padStart(2, "0")}</span></span><span className="step-label">{label}</span><span className="step-detail" data-testid={`step-${key}-detail`}>{loading && !workflow ? "…" : stepDetail(step)}</span></Link></li>;
            })}
          </ol>
          <div className="panel-footnote">The invoice anchors each reconciliation case. PO and GRN records provide the evidence and the cumulative quantity balances.</div>
        </div>
        <div className="panel exposure-panel">
          <div className="panel-heading"><div><div className="panel-kicker">Exposure</div><h2>Money to watch</h2></div></div>
          <dl className="exposure-list">
            {exposure.map(([label, value, Icon]) => <div className="exposure-row" key={label}><dt><Icon size={16} aria-hidden="true" />{label}</dt><dd>{loading && !kpis ? "…" : display(value)}</dd></div>)}
          </dl>
          <div className="muted-note">Matched share is Matched plus Matched with flags, divided by the invoices in the period.</div>
        </div>
      </section>

      <section className="home-lower-grid">
        <div className="panel recent-panel">
          <div className="panel-heading"><div><div className="panel-kicker">Recent activity</div><h2>{runs.length ? "Recent reconciliation runs" : "No run activity yet"}</h2></div><Link className="text-link" to="/reconciliation">View all <ArrowRight size={15} /></Link></div>
          {runs.length ? (
            <ul className="home-run-list">
              {runs.map((run) => (
                <li key={run.id}>
                  <span className="run-icon"><ListChecks size={17} aria-hidden="true" /></span>
                  <span className="run-meta">
                    <Link to={`/reconciliation?run_id=${encodeURIComponent(run.id)}`}>Run {run.id.slice(0, 8)}</Link>
                    <small>{run.done_cases} / {run.total_cases} invoice cases</small>
                    <span className="run-progress" aria-hidden="true"><span style={{ width: `${run.total_cases ? Math.round((run.done_cases / run.total_cases) * 100) : 0}%` }} /></span>
                  </span>
                  <strong className="run-status" data-status={run.status}>{statusLabel(run.status)}</strong>
                </li>
              ))}
            </ul>
          ) : (
            <div className="recent-empty"><span className="empty-file-icon"><FileInput size={18} /></span><span>{loading ? "Loading recent activity…" : "Upload and process documents to begin."}</span><Link className="text-link" to="/ingestion">Go to Ingestion <ArrowRight size={15} /></Link></div>
          )}
        </div>
        <AiAssistCard />
      </section>
    </>
  );
}

function periodName(period: string): string {
  const date = new Date(Number(period.slice(0, 4)), Number(period.slice(5, 7)) - 1, 1);
  return Number.isNaN(date.getTime()) ? period : date.toLocaleDateString("en-IN", { month: "long", year: "numeric" });
}
