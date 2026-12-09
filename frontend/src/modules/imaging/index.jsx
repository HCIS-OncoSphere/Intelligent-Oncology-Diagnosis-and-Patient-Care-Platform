// Owner: Aliaa (Phase 3). Backend: imaging/
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api.js";
import { Field, Msg, Table, errorText, useList } from "../../shared/ui.jsx";

const MODALITIES = [["CT", "CT"], ["MR", "MRI"], ["PT", "PET"], ["CR", "X-ray"], ["US", "Ultrasound"], ["OT", "Other"]];
const EMPTY = { patient: "", orthanc_study_uid: "", modality: "CT", body_part: "", study_date: "" };

/** Staff only: register a study that is already stored in Orthanc. */
function RegisterStudy({ onCreated }) {
  const [patients] = useList("/patients/");
  const [f, setF] = useState(EMPTY);
  const [msg, setMsg] = useState(null);
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });

  const create = async (e) => {
    e.preventDefault();
    try {
      await api("/imaging/studies/", { method: "POST", body: f });
      setMsg({ ok: true, text: "Study registered." });
      setF(EMPTY);
      onCreated();
    } catch (x) { setMsg({ ok: false, text: errorText(x) }); }
  };

  return (
    <form className="card" onSubmit={create}>
      <h3>Register study</h3>
      <label>Patient
        <select value={f.patient} onChange={set("patient")} required>
          <option value="">Choose a patient…</option>
          {patients.map((p) => <option key={p.id} value={p.id}>{p.name || "(no name)"} · {p.mrn}</option>)}
        </select>
      </label>
      <Field label="Orthanc study UID" value={f.orthanc_study_uid} onChange={set("orthanc_study_uid")} required />
      <label>Modality
        <select value={f.modality} onChange={set("modality")}>
          {MODALITIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </label>
      <Field label="Body part" value={f.body_part} onChange={set("body_part")} />
      <Field label="Study date" type="date" value={f.study_date} onChange={set("study_date")} required />
      <button className="primary">Register</button>
      <Msg m={msg} />
    </form>
  );
}

function SyncStudies({ onSynced, canOpen = true }) {
  const [mrn, setMrn] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);
  const [result, setResult] = useState(null);

  async function sync(event) {
    event.preventDefault();
    const patientMrn = mrn.trim();
    if (busy || !patientMrn) return;
    setBusy(true);
    setMsg(null);
    setResult(null);
    try {
      const studies = await api("/imaging/studies/sync/", { method: "POST", body: { mrn: patientMrn } });
      await onSynced();
      setResult({ studies, patientMrn });
    } catch (error) {
      setMsg({ ok: false, text: errorText(error) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={sync}>
      <h3>Sync studies from Orthanc</h3>
      <Field label="Patient MRN" value={mrn} onChange={(event) => setMrn(event.target.value)} disabled={busy} required />
      <button className="primary" type="submit" disabled={busy || !mrn.trim()}>
        {busy ? "Syncing…" : "Sync by MRN"}
      </button>
      <Msg m={msg} />
      {result && (
        <div role="status">
          <p>Synced {result.studies.length} {result.studies.length === 1 ? "study" : "studies"} for {result.patientMrn}.</p>
          <ul>
            {result.studies.map((study) => (
              <li key={study.id}>
                {canOpen ? (
                  <a href={`/dicom-viewer?study=${study.id}`} target="_blank" rel="noopener noreferrer">
                    Open {study.description || study.modality} ({study.study_date})
                  </a>
                ) : (
                  <span>
                    {study.description || study.modality} ({study.study_date})
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}

function Imaging({ me }) {
  const staff = me.role === "clinical" || me.role === "admin";
  const canOpen = me.role !== "admin";
  const [rows, load] = useList("/imaging/studies/");

  return (
    <>
      {staff && (
        <div className="card" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
          <div>
            <strong>Upload DICOM scans or sync from Orthanc</strong>
            <p className="hint" style={{ margin: "4px 0 0" }}>
              Pick a patient and drop DICOM files or a scan folder — everything is tagged, pushed to Orthanc, and linked automatically with zero manual entry.
            </p>
          </div>
          <Link to="/orthanc-sync" style={{ textDecoration: "none" }}>
            <button type="button" className="primary">Upload / Orthanc Sync</button>
          </Link>
        </div>
      )}
      <Table
        head={["Date", ...(staff ? ["Patient"] : []), "Modality", "Body part", "Status", ...(canOpen ? [""] : [])]}
        empty="No studies yet."
        rows={rows.map((s) => {
          const ready = (s.series?.length || 0) > 0;
          return (
            <tr key={s.id}>
              <td>{s.study_date}</td>
              {staff && <td>{s.patient_name}<br /><small>{s.patient_mrn}</small></td>}
              <td>{s.modality}</td>
              <td>{s.body_part || "—"}</td>
              <td>
                {ready ? (
                  <span className="pc-pill ok">Ready · {s.series.length}</span>
                ) : (
                  <span className="pc-pill warn">Awaiting scan</span>
                )}
              </td>
              {canOpen && (
                <td>
                  <button
                    type="button"
                    disabled={!ready}
                    title={ready ? "Open in DICOM viewer" : "Scan images have not been uploaded yet"}
                    onClick={() => window.open(`/dicom-viewer?study=${s.id}`, "_blank", "noopener")}
                  >
                    {ready ? "Open" : "No images"}
                  </button>
                </td>
              )}
            </tr>
          );
        })}
      />
      {staff && (
        <details style={{ marginTop: 12 }}>
          <summary className="hint" style={{ cursor: "pointer", fontWeight: 600, marginBottom: 12 }}>
            Advanced / Manual tools (Sync by MRN or Register by UID)
          </summary>
          <SyncStudies onSynced={load} canOpen={canOpen} />
          <RegisterStudy onCreated={load} />
        </details>
      )}
    </>
  );
}

export default { id: "imaging", label: "Imaging", order: 50, roles: ["clinical", "admin"], Component: Imaging };
