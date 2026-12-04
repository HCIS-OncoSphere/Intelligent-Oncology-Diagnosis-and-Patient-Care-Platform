import { Icon } from "../../shared/Icon.jsx";
import { Badge, Table } from "../../shared/ui.jsx";

const fmtDate = (v) => (v ? new Date(v).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");

function topConfidence(report) {
  if (typeof report.confidence === "number") return report.confidence;
  const scores = (report.findings || []).map((f) => f.confidence).filter((n) => typeof n === "number");
  return scores.length ? Math.max(...scores) : null;
}

export function AiReportsTab({ reports, cdssAvailable, onOpenStudy }) {
  if (reports === null) return <p className="hint">Loading AI reports…</p>;

  return (
    <>
      <div className="pc-ai-banner" role="note">
        <Icon name="shield" size={20} />
        <div>
          <strong>Clinician review required for all AI outputs</strong>
          <span className="hint">
            AI findings are decision-support drafts and do not become part of the patient&apos;s medical record until a clinician reviews and accepts or edits them.
          </span>
        </div>
      </div>

      {!cdssAvailable ? (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>AI / CDSS module not connected yet</h3>
          <p className="hint" style={{ marginBottom: 0 }}>
            Once the backend <code>cdss</code> app is merged, AI inference reports for this patient&apos;s studies will appear here automatically with confidence scores and clinician review actions.
          </p>
        </div>
      ) : (
        <>
          <div className="pc-section-head">
            <h3>AI analysis reports ({reports.length})</h3>
          </div>
          <Table
            head={["Generated", "Study", "Model", "Top confidence", "Status", ""]}
            empty="No AI reports have been generated for this patient yet."
            rows={reports.map((r) => {
              const conf = topConfidence(r);
              const status = String(r.status || r.review_status || "pending").toLowerCase();
              return (
                <tr key={r.id}>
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
                  <td><Badge s={status} /></td>
                  <td>
                    {r.study && (
                      <button type="button" className="sm" onClick={() => onOpenStudy(r.study)}>
                        View scan
                      </button>
                    )}
                  </td>
                </tr>
              );
            })}
          />
        </>
      )}
    </>
  );
}
