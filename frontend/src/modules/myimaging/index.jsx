// "My imaging" (patients only): your own scans in the viewer, read-only, with the reports a clinician has reviewed.
// Backend: GET /api/imaging/studies/ (own studies), GET /api/cdss/my-reports/ (own accepted/edited reports only).
import { useEffect, useMemo, useState } from "react";
import { api } from "../../api.js";
import { SessionExpiredError } from "../../shared/authFetch.js";
import { EmbeddedDicomViewer } from "../../shared/EmbeddedDicomViewer.jsx";
import { Badge, Msg, errorText, useList } from "../../shared/ui.jsx";
import "../patients/patients.css"; // the viewer's styles live here
import "./myimaging.css";

const MODALITY = { CT: "CT scan", MR: "MRI", PT: "PET scan", CR: "X-ray", US: "Ultrasound", OT: "Imaging" };
const date = (d) => (d ? new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", year: "numeric" }).format(new Date(d)) : "");
const title = (s) => `${MODALITY[s.modality] || s.modality}${s.body_part ? ` · ${s.body_part}` : ""}`;
const STATUS = { accepted: "Reviewed", edited: "Reviewed and updated" };

function Report({ r }) {
  return (
    <article className="mi-report">
      <h4>
        Report <Badge s={r.status} /> <small className="hint">{STATUS[r.status] || r.status}</small>
      </h4>
      {r.summary ? <p>{r.summary}</p> : <p className="hint">No written summary.</p>}
      {r.findings.length > 0 && (
        <ul className="mi-findings">
          {r.findings.map((f) => (
            <li key={f.id}>
              {f.text}
              {f.slice_index != null ? <small className="hint"> (image {f.slice_index + 1}{f.approx_diameter_mm ? `, about ${f.approx_diameter_mm} mm` : ""})</small> : null}
            </li>
          ))}
        </ul>
      )}
      <small className="hint">
        {r.reviewed_by_name ? `Reviewed by ${r.reviewed_by_name}` : "Reviewed by your care team"}
        {r.reviewed_at ? ` on ${date(r.reviewed_at)}` : ""}
      </small>
    </article>
  );
}

function MyImaging() {
  const [studies] = useList("/imaging/studies/");
  const [reports, , reportsErr] = useReports();
  const [pickedId, setPickedId] = useState(null);
  const [expired, setExpired] = useState(false);

  // the viewer's image requests renew the login on their own; if that finally fails, say so instead of showing blank slices
  useEffect(() => {
    const on = () => setExpired(true);
    window.addEventListener("oncosphere:session-expired", on);
    return () => window.removeEventListener("oncosphere:session-expired", on);
  }, []);

  const study = studies.find((s) => s.id === pickedId) || studies[0] || null;
  const mine = useMemo(() => reports.filter((r) => study && r.study === study.id), [reports, study]);

  if (expired) {
    return (
      <div className="card">
        <Msg m={{ ok: false, text: new SessionExpiredError().message }} />
        <button type="button" className="primary" onClick={() => window.location.reload()}>Sign in again</button>
      </div>
    );
  }
  if (!studies.length) {
    return (
      <div className="card">
        <strong>No scans yet</strong>
        <p className="hint">When your care team adds a scan to your record, it will appear here.</p>
      </div>
    );
  }

  return (
    <div className="mi-layout">
      <div className="card">
        <h3>Your scans</h3>
        <ul className="mi-list">
          {studies.map((s) => (
            <li key={s.id}>
              <button type="button" className="mi-study" aria-current={study?.id === s.id} onClick={() => setPickedId(s.id)}>
                <strong>{title(s)}</strong>
                <small>{date(s.study_date)}{s.description ? ` · ${s.description}` : ""}</small>
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div style={{ display: "grid", gap: 18 }}>
        <EmbeddedDicomViewer key={study.id} study={study} readOnly />
        <div className="card">
          <h3>Reports for this scan</h3>
          {reportsErr && <Msg m={{ ok: false, text: reportsErr }} />}
          {mine.length ? mine.map((r) => <Report key={r.id} r={r} />) : (
            <p className="hint">There is no reviewed report for this scan yet. Your doctor will add it after reviewing the images.</p>
          )}
          <p className="mi-note">
            These notes were checked by a clinician. They are not a replacement for talking to your doctor about what they mean for you.
          </p>
        </div>
      </div>
    </div>
  );
}

// useList() swallows errors; here an error should be visible, so this small loader keeps the message.
function useReports() {
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const load = () => api("/cdss/my-reports/").then((r) => { setRows(r); setErr(""); }).catch((e) => { setRows([]); setErr(errorText(e)); });
  useEffect(() => { load(); }, []);
  return [rows, load, err];
}

export default {
  id: "my-imaging",
  label: "My imaging",
  description: "Your scans and the reports your care team has reviewed.",
  order: 50,
  roles: ["patient"],
  Component: MyImaging,
};
