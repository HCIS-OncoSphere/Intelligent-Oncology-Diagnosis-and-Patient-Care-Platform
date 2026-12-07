import { useEffect, useState } from "react";
import { api } from "../../api.js";
import { Icon } from "../../shared/Icon.jsx";
import { Badge, Msg, Table, errorText } from "../../shared/ui.jsx";
import { useQueryState } from "../../shared/url.js";
import { ReportDetail } from "../cdss/index.jsx";

const fmtDate = (v) => (v ? new Date(v).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");

function topConfidence(report) {
  if (typeof report.overall_confidence === "number") return report.overall_confidence;
  if (typeof report.confidence === "number") return report.confidence;
  const scores = (report.findings || []).map((f) => f.confidence).filter((n) => typeof n === "number");
  return scores.length ? Math.max(...scores) : null;
}

export function AiReportsTab({ reports, studies = [], cdssAvailable, onOpenStudy, onReload }) {
  const [rawSelected, setSelectedId] = useQueryState("report", "", { replace: true });
  const [studyId, setStudyId] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  useEffect(() => {
    if (!studyId && studies.length) setStudyId(String(studies[0].id));
  }, [studies, studyId]);

  if (reports === null) return <p className="hint">Loading AI reports…</p>;

  const activeReport =
    (rawSelected && reports.find((r) => String(r.id) === String(rawSelected))) ||
    reports[0] ||
    null;

  const runAnalysis = async (e) => {
    e.preventDefault();
    if (!studyId || busy) return;
    setBusy(true);
    setMsg(null);
    try {
      const created = await api("/cdss/reports/analyze/", {
        method: "POST",
        body: { study: Number(studyId) },
      });
      setMsg({ ok: true, text: `AI report #${created.id} generated (Pending review).` });
      setSelectedId(String(created.id));
      onReload?.();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <div className="pc-ai-banner" role="note">
        <Icon name="shield" size={20} />
        <div>
          <strong>Clinician must review all AI outputs</strong>
          <span className="hint">
            AI findings are decision-support drafts and do not become part of the patient&apos;s medical record until a clinician reviews and accepts or edits them.
          </span>
        </div>
      </div>

      {!cdssAvailable ? (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>AI / CDSS module not connected yet</h3>
          <p className="hint" style={{ marginBottom: 0 }}>
            Once the backend <code>cdss</code> app is enabled, AI inference reports for this patient&apos;s studies will appear here automatically with confidence scores and clinician review actions.
          </p>
        </div>
      ) : (
        <>
          {studies.length > 0 && (
            <form className="card form-row" onSubmit={runAnalysis} style={{ marginBottom: 16 }}>
              <label style={{ flex: 1, minWidth: 220 }}>
                Run AI analysis on patient study
                <select value={studyId} onChange={(e) => setStudyId(e.target.value)} disabled={busy}>
                  {studies.map((s) => (
                    <option key={s.id} value={s.id}>
                      #{s.id} · {s.modality} {s.body_part || ""} ({s.study_date})
                    </option>
                  ))}
                </select>
              </label>
              <button type="submit" className="primary" disabled={busy || !studyId}>
                {busy ? "Running analysis…" : "Run AI analysis"}
              </button>
            </form>
          )}
          <Msg m={msg} />

          <div className="pc-section-head">
            <h3>AI analysis reports ({reports.length})</h3>
            <span className="hint">Select a report to inspect findings, slice boxes, and accept / edit / reject</span>
          </div>
          <Table
            head={["Generated", "Study", "Model", "Confidence", "Findings", "Status", ""]}
            empty="No AI reports have been generated for this patient yet."
            rows={reports.map((r) => {
              const conf = topConfidence(r);
              const status = String(r.status || r.review_status || "pending_review").toLowerCase();
              const isSelected = activeReport?.id === r.id;
              return (
                <tr
                  key={r.id}
                  className={`pc-study-row${isSelected ? " pc-study-row-active" : ""}`}
                  onClick={() => setSelectedId(String(r.id))}
                >
                  <td>{fmtDate(r.created_at)}</td>
                  <td>{r.study_description || (r.study ? `Study #${r.study}` : "—")}</td>
                  <td><code>{r.model_version || r.model_name || "—"}</code></td>
                  <td>
                    {conf != null ? (
                      <span className="pc-conf-bar">
                        <span className="pc-conf-track">
                          <span className="pc-conf-fill" style={{ width: `${Math.round(conf * 100)}%` }} />
                        </span>
                        <strong>{Math.round(conf * 100)}%</strong>
                      </span>
                    ) : "—"}
                  </td>
                  <td>{r.findings?.length ?? 0}</td>
                  <td><Badge s={status} /></td>
                  <td>
                    <button
                      type="button"
                      className={`sm${isSelected ? " primary" : ""}`}
                      onClick={(e) => { e.stopPropagation(); setSelectedId(String(r.id)); }}
                    >
                      {status === "pending_review" ? "Review" : "Inspect"}
                    </button>
                    {r.study && (
                      <button
                        type="button"
                        className="sm"
                        onClick={(e) => { e.stopPropagation(); onOpenStudy(r.study); }}
                      >
                        View scan
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          />

          {activeReport && (
            <ReportDetail
              report={activeReport}
              studies={studies}
              onReviewed={() => onReload?.()}
            />
          )}
        </>
      )}
    </>
  );
}
