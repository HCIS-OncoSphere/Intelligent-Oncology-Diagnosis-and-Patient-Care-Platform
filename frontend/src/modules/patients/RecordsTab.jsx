import { Link } from "react-router-dom";
import { Badge, Msg, Table } from "../../shared/ui.jsx";
import { PrintPatientRecords } from "../records/PatientSummary.jsx";

const dateTime = (v) => (v ? new Date(v).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—");

export function RecordsTab({ patientId, chart, error, onReload }) {
  if (error) {
    return (
      <div className="card">
        <Msg m={{ ok: false, text: error }} />
        <button type="button" onClick={onReload} style={{ marginTop: 10 }}>Try again</button>
      </div>
    );
  }
  if (!chart) return <p className="hint">Loading medical records…</p>;

  const visits = chart.visits || [];
  const plans = chart.plans || [];
  const orders = chart.orders || [];

  return (
    <>
      <div className="pc-section-head">
        <h3>Visit notes &amp; diagnoses ({visits.length})</h3>
        <div className="pc-record-actions">
          <Link to={patientId ? `/records?patient=${patientId}` : "/records"} className="hint">Open full Records editor →</Link>
          <PrintPatientRecords name={chart.name} mrn={chart.mrn} records={visits} plans={plans} orders={orders} />
        </div>
      </div>
      <Table
        head={["Visit date", "Doctor", "Notes", "Diagnoses (ICD-10)", "Prescriptions", "Follow-up"]}
        empty="No clinical visits recorded for this patient yet."
        rows={visits.map((r) => {
          const diagnoses = r.diagnoses || [];
          const rx = (r.prescriptions || [])
            .map((p) => [p.medication, p.dosage, p.frequency, p.duration].filter(Boolean).join(" · "))
            .join("; ");
          return (
            <tr key={r.id}>
              <td>
                <strong>{dateTime(r.appointment_start_time || r.created_at)}</strong>
                {r.appointment && <div><small>Appointment #{r.appointment}</small></div>}
              </td>
              <td>{r.doctor_name || "—"}</td>
              <td>{r.notes || "—"}</td>
              <td>
                {diagnoses.length ? (
                  <div className="pc-dx-list">
                    {diagnoses.map((d) => (
                      <div key={d.icd10_code}>
                        {d.is_primary ? <strong>{d.icd10_code}</strong> : d.icd10_code}
                        {d.description ? ` ${d.description}` : ""}
                        {d.is_primary && <span className="pc-pill accent" style={{ marginLeft: 6 }}>Primary</span>}
                      </div>
                    ))}
                  </div>
                ) : "—"}
              </td>
              <td>{rx || "—"}</td>
              <td>
                {r.follow_up_recommendation || "—"}
                {r.follow_up_appointment && (
                  <div>
                    <small>
                      #{r.follow_up_appointment.id} · {dateTime(r.follow_up_appointment.start_time)}{" "}
                      <Badge s={r.follow_up_appointment.status} />
                    </small>
                  </div>
                )}
              </td>
            </tr>
          );
        })}
      />

      <div className="pc-section-head">
        <h3>Treatment plans ({plans.length})</h3>
      </div>
      <Table
        head={["Type", "Description", "Dates", "Status"]}
        empty="No treatment plans recorded."
        rows={plans.map((p) => (
          <tr key={p.id}>
            <td><strong>{p.type}</strong></td>
            <td>{p.description || "—"}</td>
            <td>{p.start_date} – {p.end_date || "ongoing"}</td>
            <td><Badge s={p.status} /></td>
          </tr>
        ))}
      />

      <div className="pc-section-head">
        <h3>Clinical orders &amp; results ({orders.length})</h3>
      </div>
      <Table
        head={["Ordered", "Type", "Details", "Status", "Results"]}
        empty="No clinical orders recorded."
        rows={orders.map((o) => {
          const imagingMeta = [o.modality, o.body_part].filter(Boolean).join(" · ");
          return (
            <tr key={o.id}>
              <td>
                {dateTime(o.ordered_at)}
                {o.appointment && <div><small>Appointment #{o.appointment}</small></div>}
              </td>
              <td><Badge s={o.order_type} /></td>
              <td>
                {imagingMeta && <div><strong>{imagingMeta}</strong></div>}
                {o.description || (imagingMeta ? "" : "—")}
              </td>
              <td><Badge s={o.status} /></td>
              <td>
                {o.results?.length
                  ? o.results.map((res) => <div key={res.id}>{res.result_text}</div>)
                  : <small>Pending</small>}
              </td>
            </tr>
          );
        })}
      />
    </>
  );
}
