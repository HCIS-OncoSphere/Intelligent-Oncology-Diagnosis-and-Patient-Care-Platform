import { useState } from "react";
import { Link } from "react-router-dom";
import { createPortal } from "react-dom";
import { authFetch } from "../../shared/authFetch.js";
import { Badge, Table } from "../../shared/ui.jsx";
import "./records.css";

export const dateTime = value => new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
export const visitDate = record => record.appointment_start_time || record.created_at;
const diagnosesText = record => (record.diagnoses || []).map(d => `${d.icd10_code} ${d.description}`).join(", ");
const prescriptionsText = record => (record.prescriptions || []).map(p =>
  [p.medication, p.dosage, p.frequency, p.duration, p.instructions].filter(Boolean).join(" · ")).join(", ");

function SnapshotButton({ url, label }) {
  const [busy, setBusy] = useState(false);
  const open = async () => {
    setBusy(true);
    try {
      const res = await authFetch(url);
      if (!res.ok) return;
      const blobUrl = URL.createObjectURL(await res.blob());
      window.open(blobUrl, "_blank", "noopener");
    } finally {
      setBusy(false);
    }
  };
  return (
    <button type="button" className="sm" disabled={busy} onClick={open}>
      {busy ? "Opening…" : label}
    </button>
  );
}

export function HistoryTable({ records, empty, onBook }) {
  return <Table head={["Visit date", "Doctor", "Visit notes", "Diagnoses", "Prescriptions", "Follow-up"]} empty={empty}
    rows={records.map(record => {
      const booking = record.follow_up_appointment;
      const imgs = record.imaging_annotations || [];
      return <tr key={record.id}>
        <td>{dateTime(visitDate(record))}{record.appointment && <small>Appointment #{record.appointment}</small>}</td>
        <td>{record.doctor_name}</td>
        <td>
          {record.notes || "—"}
          {imgs.map(ia => (
            <div key={ia.id} style={{ marginTop: 6, fontSize: 12 }}>
              <strong>{ia.modality}{ia.body_part ? ` · ${ia.body_part}` : ""}</strong>
              {ia.annotation_count > 0 && <span> ({ia.annotation_count} annotations)</span>}
              {ia.notes && <div>{ia.notes}</div>}
              {ia.has_snapshot && ia.snapshot_url && (
                <div style={{ marginTop: 4 }}>
                  <SnapshotButton url={ia.snapshot_url} label="View annotated scan" />
                </div>
              )}
            </div>
          ))}
        </td>
        <td>{diagnosesText(record) || "—"}</td>
        <td>{prescriptionsText(record) || "—"}</td>
        <td>{record.follow_up_recommendation || "—"}
          {booking && <small>#{booking.id} · {dateTime(booking.start_time)} <Badge s={booking.status} />
            {onBook && <Link to="/appointments?view=list">View my appointments</Link>}</small>}
          {onBook && record.follow_up_recommendation && (!booking || booking.status === "cancelled") &&
            <button type="button" onClick={() => onBook(record)}>Book follow-up</button>}</td>
      </tr>;
    })} />;
}

function PatientSummary({ name, records, plans, orders }) {
  return createPortal(<article className="records-print">
    <h1>OncoSphere Patient Summary</h1>
    <p>{name}</p>
    <h2>Medical history</h2>
    <HistoryTable records={records} empty="No visits recorded." />
    <h2>Treatment plans</h2>
    <Table head={["Type", "Description", "Dates", "Status"]} empty="No treatment plans recorded."
      rows={plans.map(p => <tr key={p.id}><td>{p.type}</td><td>{p.description}</td>
        <td>{p.start_date} – {p.end_date || "ongoing"}</td><td>{p.status}</td></tr>)} />
    <h2>Orders and results</h2>
    <Table head={["Type", "Description", "Status", "Results"]} empty="No orders recorded."
      rows={orders.map(o => <tr key={o.id}><td>{o.order_type}</td><td>{[o.modality, o.body_part, o.description].filter(Boolean).join(" · ") || "—"}</td><td>{o.status}</td>
        <td>{(o.results || []).map(r => <p key={r.id}>{r.result_text}</p>)}</td></tr>)} />
  </article>, document.body);
}

export function PrintPatientRecords({ name, mrn, records, plans, orders }) {
  return (
    <>
      <button type="button" onClick={() => window.print()}>Print / save as PDF</button>
      <PatientSummary name={[name, mrn].filter(Boolean).join(" · ")} records={records} plans={plans} orders={orders} />
    </>
  );
}
