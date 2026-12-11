import { useEffect, useState } from "react";
import { safeUrl, VERDICTS } from "../lib/format.js";
import { EvidenceLedger, Flags } from "./Evidence.jsx";
import { Icon } from "./Icons.jsx";
import { NextSteps } from "./Actions.jsx";
import { SerpPanel } from "./SerpPanel.jsx";
import { Metrics, VerdictReveal } from "./Verdict.jsx";
import { WebsiteVerification } from "./WebsiteVerification.jsx";

const PAGE_SIZE = 20;
const VERDICT_VALUES = ["LIKELY_LEGIT", "SUSPICIOUS", "LIKELY_SCAM", "NOT_ENOUGH_EVIDENCE"];

function displayDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
}

function requestError(response, body) {
  return body?.detail || body?.error || `Request failed (${response.status}).`;
}

export function VerificationHistory({ apiBase = "", onBack, latestVerificationId }) {
  const [records, setRecords] = useState([]);
  const [total, setTotal] = useState(0);
  const [totalSaved, setTotalSaved] = useState(0);
  const [searchText, setSearchText] = useState("");
  const [search, setSearch] = useState("");
  const [verdictFilter, setVerdictFilter] = useState("");
  const [sort, setSort] = useState("newest");
  const [page, setPage] = useState(0);
  const [refresh, setRefresh] = useState(0);
  const [selectedId, setSelectedId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [actionError, setActionError] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchText.trim());
      setPage(0);
    }, 250);
    return () => clearTimeout(timer);
  }, [searchText]);

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      search,
      sort,
      offset: String(page * PAGE_SIZE),
      limit: String(PAGE_SIZE),
    });
    if (verdictFilter) params.set("verdict", verdictFilter);
    setLoading(true);
    setError("");
    fetch(`${apiBase}/api/history?${params}`, {
      credentials: "include",
      signal: controller.signal,
    })
      .then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(requestError(response, body));
        if (!Array.isArray(body.items) || !Number.isFinite(body.total)) {
          throw new Error("History service returned an invalid response.");
        }
        return body;
      })
      .then((body) => {
        if (controller.signal.aborted) return;
        setRecords(Array.isArray(body.items) ? body.items : []);
        setTotal(Number.isFinite(body.total) ? body.total : 0);
        setTotalSaved(Number.isFinite(body.total_saved) ? body.total_saved : body.total || 0);
      })
      .catch((fetchError) => {
        if (!controller.signal.aborted) setError(fetchError.message || "Unable to load verification history. Please try again.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [apiBase, search, verdictFilter, sort, page, refresh, latestVerificationId]);

  const deleteRecord = async (record) => {
    const label = record.company_name || "this verification";
    if (!window.confirm(
      `Delete the investigation for ${label} and its saved career assistance results? This cannot be undone.`,
    )) return;
    setActionError("");
    try {
      const response = await fetch(
        `${apiBase}/api/history/${encodeURIComponent(record.id)}`,
        { method: "DELETE", credentials: "include" },
      );
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(requestError(response, body));
      setRefresh((value) => value + 1);
    } catch (deleteError) {
      setActionError(deleteError.message || "Could not delete this verification. Please try again.");
    }
  };

  const clearHistory = async () => {
    if (!window.confirm(
      "Delete all saved investigations and associated career assistance results for this browser session? This cannot be undone.",
    )) return;
    setActionError("");
    try {
      const response = await fetch(`${apiBase}/api/history`, {
        method: "DELETE",
        credentials: "include",
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(requestError(response, body));
      setPage(0);
      setSelectedId(null);
      setRefresh((value) => value + 1);
    } catch (deleteError) {
      setActionError(deleteError.message || "Could not clear verification history. Please try again.");
    }
  };

  return (
    <main id="history" className="wrap history-page">
      {selectedId ? (
        <SavedVerificationDetail
          apiBase={apiBase}
          verificationId={selectedId}
          onBack={() => setSelectedId(null)}
        />
      ) : (
        <>
          <div className="history-heading">
            <div>
              <p className="eyebrow">Your saved investigations</p>
              <h1>Verification History</h1>
              <p>View, manage and download your previous job and internship investigations.</p>
            </div>
            <button type="button" className="btn btn-ghost" onClick={onBack}>
              <Icon name="arrow" /> Back to Verification
            </button>
          </div>
          <section className="card history-controls" aria-label="History filters">
            <div className="history-total"><b>{totalSaved}</b><span>Total saved verifications</span></div>
            <label className="history-search">
              <span className="sr-only">Search verification history</span>
              <Icon name="google" />
              <input
                type="search"
                value={searchText}
                onChange={(event) => setSearchText(event.target.value)}
                placeholder="Search by company name or job role..."
              />
            </label>
            <label className="history-filter">
              <span>Verdict</span>
              <select value={verdictFilter} onChange={(event) => { setVerdictFilter(event.target.value); setPage(0); }}>
                <option value="">All verdicts</option>
                {VERDICT_VALUES.map((value) => (
                  <option value={value} key={value}>{VERDICTS[value].label}</option>
                ))}
              </select>
            </label>
            <label className="history-filter">
              <span>Sort by</span>
              <select value={sort} onChange={(event) => { setSort(event.target.value); setPage(0); }}>
                <option value="newest">Newest first</option>
                <option value="oldest">Oldest first</option>
              </select>
            </label>
            <button
              type="button"
              className="btn btn-danger btn-sm"
              onClick={clearHistory}
              disabled={!totalSaved || loading}
            >
              <Icon name="trash" /> Clear History
            </button>
          </section>

          {actionError && <p className="history-error" role="alert">{actionError}</p>}
          {loading ? (
            <div className="history-state" role="status"><span className="spinner" /> Loading verification history…</div>
          ) : error ? (
            <div className="history-state history-state-error" role="alert">
              <p>Unable to load verification history. Please try again.</p>
              <p className="muted small">{error}</p>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRefresh((value) => value + 1)}>
                Retry
              </button>
            </div>
          ) : records.length === 0 ? (
            <div className="history-state history-empty">
              <Icon name="history" size={30} />
              <h2>{search || verdictFilter ? "No matching verifications" : "No verification history yet."}</h2>
              <p>
                {search || verdictFilter
                  ? "Try a different search or verdict filter."
                  : "Verify your first job or internship opportunity to get started."}
              </p>
              <button type="button" className="btn btn-dark" onClick={onBack}>Start Verification</button>
            </div>
          ) : (
            <div className="history-records">
              {records.map((record) => (
                <HistoryCard
                  key={record.id}
                  record={record}
                  apiBase={apiBase}
                  onView={() => setSelectedId(record.id)}
                  onDelete={() => deleteRecord(record)}
                />
              ))}
            </div>
          )}
          {!loading && !error && total > PAGE_SIZE && (
            <div className="history-pagination">
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={page === 0}
                onClick={() => setPage((value) => Math.max(0, value - 1))}
              >
                Previous
              </button>
              <span>Page {page + 1} of {Math.ceil(total / PAGE_SIZE)}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={(page + 1) * PAGE_SIZE >= total}
                onClick={() => setPage((value) => value + 1)}
              >
                Next
              </button>
            </div>
          )}
        </>
      )}
    </main>
  );
}

function HistoryCard({ record, apiBase, onView, onDelete }) {
  const verdict = VERDICTS[record.verdict];
  return (
    <article className="history-card">
      <div className="history-card-main">
        <div className="history-card-heading">
          <div>
            <h2>{record.company_name || "Company not identified"}</h2>
            <p>{record.job_role || "Role not identified"}</p>
          </div>
          <span className={`history-verdict v-${record.verdict}`}>
            {verdict?.label || record.verdict}
          </span>
        </div>
        <div className="history-card-meta">
          <span>{displayDate(record.created_at)}</span>
          <span>{String(record.input_type || "text").toUpperCase()} input</span>
          {Number.isFinite(record.risk_score) && <span>Risk score {record.risk_score}/100</span>}
        </div>
      </div>
      <div className="history-card-actions">
        <button type="button" className="btn btn-ghost btn-sm" onClick={onView}>View Details</button>
        <a
          className="btn btn-ghost btn-sm"
          href={`${apiBase}/api/history/${encodeURIComponent(record.id)}/download`}
        >
          <Icon name="download" /> Download Report
        </a>
        <button type="button" className="btn btn-danger btn-sm" onClick={onDelete}>
          <Icon name="trash" /> Delete
        </button>
      </div>
    </article>
  );
}

function SavedVerificationDetail({ apiBase, verificationId, onBack }) {
  const [record, setRecord] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    fetch(`${apiBase}/api/history/${encodeURIComponent(verificationId)}`, {
      credentials: "include",
      signal: controller.signal,
    })
      .then(async (response) => {
        const body = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(requestError(response, body));
        if (!body || typeof body.verification_result !== "object") {
          throw new Error("History service returned an invalid report.");
        }
        return body;
      })
      .then((data) => {
        if (!controller.signal.aborted) setRecord(data);
      })
      .catch((fetchError) => {
        if (!controller.signal.aborted) setError(fetchError.message || "Unable to load this saved verification.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [apiBase, verificationId]);

  if (loading) {
    return <div className="history-state" role="status"><span className="spinner" /> Loading saved report…</div>;
  }
  if (error || !record) {
    return (
      <div className="history-state history-state-error" role="alert">
        <p>Unable to load this saved verification.</p>
        {error && <p className="muted small">{error}</p>}
        <button type="button" className="btn btn-ghost btn-sm" onClick={onBack}>Back to History</button>
      </div>
    );
  }

  const report = record.verification_result || {};
  const verdict = report.verdict || {};
  const claims = report.claims || {};
  return (
    <section className="saved-report" aria-label="Saved verification report">
      <div className="history-heading">
        <div>
          <p className="eyebrow">Saved Verification Report</p>
          <h1>{record.company_name || "Previous verification"}</h1>
          <p>Originally verified on: {displayDate(record.created_at)}</p>
        </div>
        <div className="history-detail-actions">
          <button type="button" className="btn btn-ghost" onClick={onBack}>
            <Icon name="arrow" /> Back to History
          </button>
          <a
            className="btn btn-dark"
            href={`${apiBase}/api/history/${encodeURIComponent(record.id)}/download`}
          >
            <Icon name="download" /> Download Report (PDF)
          </a>
        </div>
      </div>
      <p className="history-stale-note">
        This report reflects evidence available at the time of the original investigation.
        Recruitment information and website availability may have changed since then.
      </p>
      <section className="card saved-opportunity">
        <h2>Opportunity Details</h2>
        <dl>
          <div><dt>Company</dt><dd>{claims.company_name || "Not identified"}</dd></div>
          <div><dt>Job / internship role</dt><dd>{claims.claimed_role || "Not identified"}</dd></div>
          <div><dt>Input type</dt><dd>{String(record.input_type || "text").toUpperCase()}</dd></div>
          {claims.office_address && <div><dt>Location</dt><dd>{claims.office_address}</dd></div>}
          {claims.stipend_or_salary && <div><dt>Salary / stipend</dt><dd>{claims.stipend_or_salary}</dd></div>}
          {claims.sender_email && <div><dt>Recruiter email</dt><dd>{claims.sender_email}</dd></div>}
          {!claims.sender_email && report.domain?.sender_email_status === "NOT_PROVIDED" && (
            <div><dt>Recruiter email</dt><dd>Not provided</dd></div>
          )}
        </dl>
        {report.offer && (
          <details>
            <summary>View saved job / internship details</summary>
            <p className="saved-offer-text">{report.offer}</p>
          </details>
        )}
      </section>
      <VerdictReveal verdict={verdict} />
      <WebsiteVerification data={report.website_verification} historical />
      <Metrics verdict={verdict} stats={report.stats} domain={report.domain} />
      <EvidenceLedger checks={verdict.claim_checks || []} />
      <Flags red={verdict.red_flags || []} green={verdict.green_flags || []} />
      <div className="two-col"><NextSteps verdict={verdict} /></div>
      {Array.isArray(report.stats?.search_log) && report.stats.search_log.length > 0 && (
        <SerpPanel log={report.stats.search_log} />
      )}
      {(report.agent_activity?.length > 0 || report.agent_findings?.length > 0) && (
        <section className="card saved-career-results">
          <p className="eyebrow">Investigation workflow</p>
          <h2>Agent Findings</h2>
          {report.agent_findings?.map((finding, index) => (
            <article key={`${finding.agent}-${index}`}>
              <h3>{finding.agent}</h3>
              <p className="saved-offer-text">{finding.summary}</p>
            </article>
          ))}
          {report.agent_activity?.length > 0 && (
            <ul>{report.agent_activity.map((summary) => <li key={summary}>{summary}</li>)}</ul>
          )}
        </section>
      )}
      {record.career_assistance?.length > 0 && (
        <section className="card saved-career-results">
          <p className="eyebrow">Previously generated</p>
          <h2>Career Assistance Results</h2>
          {record.career_assistance.map((item) => (
            <article key={item.id}>
              <h3>{String(item.module_type).replace(/-/g, " ")}</h3>
              {item.module_type === "career-chat" ? (
                <>
                  <p><b>Question:</b> {item.generated_result?.question}</p>
                  <p><b>Answer:</b> {item.generated_result?.response?.answer}</p>
                  {(item.generated_result?.response?.sources || []).map((source) => {
                    const href = safeUrl(source.url);
                    return href ? (
                      <a key={source.id} href={href} target="_blank" rel="noopener noreferrer">
                        {source.title || source.url}
                      </a>
                    ) : null;
                  })}
                </>
              ) : (
                <pre>{JSON.stringify(item.generated_result, null, 2)}</pre>
              )}
            </article>
          ))}
        </section>
      )}
    </section>
  );
}
