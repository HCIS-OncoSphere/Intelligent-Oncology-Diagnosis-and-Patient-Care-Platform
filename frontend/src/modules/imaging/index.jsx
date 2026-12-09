// Owner: Aliaa (Phase 3). Backend: imaging/
import { useEffect, useState } from "react";
import { api } from "../../api.js";
import { Msg, Table, errorText } from "../../shared/ui.jsx";

function Imaging({ me }) {
  const canOpen = me.role === "clinical";
  const [patients, setPatients] = useState(null);
  const [patientsError, setPatientsError] = useState("");
  const [patientId, setPatientId] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const patient = patients?.find((row) => String(row.id) === patientId);

  useEffect(() => {
    let active = true;
    api("/patients/")
      .then((rows) => { if (active) setPatients(rows); })
      .catch((err) => { if (active) setPatientsError(errorText(err)); });
    return () => { active = false; };
  }, []);

  async function search(event) {
    event.preventDefault();
    if (busy || !patient?.mrn) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const studies = await api("/imaging/studies/sync/", {
        method: "POST",
        body: { mrn: patient.mrn },
      });
      studies.sort((a, b) => b.study_date.localeCompare(a.study_date) || b.id - a.id);
      setResult({ studies, mrn: patient.mrn });
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className="card" onSubmit={search}>
        <h3>Find patient studies</h3>
        <label>Patient
          <select
            value={patientId}
            onChange={(event) => {
              setPatientId(event.target.value);
              setResult(null);
              setError("");
            }}
            disabled={busy || !patients}
            required
          >
            <option value="">{!patients && !patientsError ? "Loading patients…" : "Choose a patient…"}</option>
            {patients?.map((row) => (
              <option key={row.id} value={row.id}>
                {row.name || "(no name)"} · {row.mrn}
              </option>
            ))}
          </select>
        </label>
        <button type="submit" className="primary" disabled={busy || !patient?.mrn}>
          {busy ? "Searching…" : "Search by MRN"}
        </button>
        <Msg m={patientsError || error ? { ok: false, text: patientsError || error } : null} />
        {result && (
          <p role="status">
            Found {result.studies.length} {result.studies.length === 1 ? "study" : "studies"} for {result.mrn}.
          </p>
        )}
      </form>
      <Table
        head={["Date", "Patient", "Modality", "Body part", "Status", ...(canOpen ? [""] : [])]}
        empty={busy ? "Searching Orthanc…" : error ? "No search results." : "Choose a patient to search for studies."}
        rows={(result?.studies || []).map((s) => {
          const ready = s.series?.some((series) => series.num_instances > 0);
          return (
            <tr key={s.id}>
              <td>{s.study_date}</td>
              <td>{s.patient_name}<br /><small>{s.patient_mrn}</small></td>
              <td>{s.modality}</td>
              <td>{s.body_part || "—"}</td>
              <td>
                {ready ? (
                  <span className="pc-pill ok">Ready</span>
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
    </>
  );
}

export default { id: "imaging", label: "Imaging", order: 50, roles: ["clinical", "admin"], Component: Imaging };
