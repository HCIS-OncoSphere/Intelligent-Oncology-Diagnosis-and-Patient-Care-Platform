import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";
import { api } from "../../api.js";
import { Field, Msg, Table, errorText, useList } from "../../shared/ui.jsx";
import {
  ImagingItemsEditor,
  joinBodyParts,
  makeDefaultItem,
  validateImagingItems,
} from "../../shared/ImagingOrderFields.jsx";
import { useQueryState } from "../../shared/url.js";
import { BookingWizard } from "../appointments/BookingWizard.jsx";
import { dateTime, HistoryTable, PrintPatientRecords, visitDate } from "./PatientSummary.jsx";

function FollowUpBooking({ me, record, onDone, onBack }) {
  const [prices] = useList("/services/visit-prices/");
  const [nextFree] = useList("/doctors/next-free/");
  return <div className="ap-book-wrap">
    <BookingWizard me={me} doctors={[{ id: record.doctor, name: record.doctor_name }]}
      nextFree={Object.fromEntries(nextFree.map(slot => [slot.doctor, slot]))}
      prices={Object.fromEntries(prices.map(item => [item.reason.toLowerCase(), item]))}
      followUp={record} onDone={onDone} onStopFollowUp={onBack} />
  </div>;
}

function PlanStatusForm({ plan, busy, onUpdate }) {
  const [status, setStatus] = useState(plan.status);
  useEffect(() => { setStatus(plan.status); }, [plan.status]);
  return <form onSubmit={event => { event.preventDefault(); onUpdate(plan, status); }}>
    <select aria-label="Plan status" name="status" value={status}
      onChange={event => setStatus(event.target.value)}>
      {["active", "completed", "cancelled"].map(s => <option key={s} value={s}>{s}</option>)}
    </select>
    <button disabled={busy}>Update</button>
  </form>;
}

export function RecordsChart({ me, patient, clinician, embedded = false, refreshKey = 0, onChanged = null, onOpenStudy = null }) {
  const [data, setData] = useState(null);
  const [message, setMessage] = useState(null);
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [appointments, setAppointments] = useState(null);
  const [orderAppointments, setOrderAppointments] = useState([]);
  const [orderType, setOrderType] = useState("lab");
  const [imagingItems, setImagingItems] = useState(() => [makeDefaultItem()]);
  const [icdCodes, setIcdCodes] = useState([]);
  const [filter, setFilter] = useState("all");
  const [followUp, setFollowUp] = useState(null);
  const bump = () => {
    if (onChanged) onChanged();
    else setRevision(value => value + 1);
  };
  useEffect(() => {
    let active = true;
    const query = patient ? "?patient=" + patient : "";
    api("/records/chart/" + query).then(chart => {
      if (!active) return;
      if (chart.viewer !== me.id || (patient && String(chart.patient) !== String(patient))) {
        throw new Error("Your session changed. Sign in again to open this chart.");
      }
      setData(chart);
    })
      .catch(err => { if (active) { setData(null); setMessage({ ok: false, text: errorText(err) }); } });
    return () => { active = false; };
  }, [me.id, patient, revision, refreshKey]);

  useEffect(() => {
    if (!clinician) return;
    let active = true;
    api("/icd10/").then(rows => { if (active) setIcdCodes(Array.isArray(rows) ? rows : []); }).catch(() => {});
    api("/doctors/").then(doctors => {
      const doctor = doctors.find(d => d.is_me);
      return doctor ? api(`/appointments/?patient=${patient}&doctor=${doctor.id}`) : [];
    }).then(rows => {
      if (!active) return;
      const now = Date.now();
      setAppointments(rows.filter(a => a.status === "scheduled" && new Date(a.start_time).getTime() <= now).reverse());
      setOrderAppointments(rows.filter(a => a.status !== "cancelled" && a.status !== "no_show").reverse());
    }).catch(err => {
      if (active) {
        setAppointments(null);
        setOrderAppointments([]);
        setMessage({ ok: false, text: `Could not load appointments. ${errorText(err)}` });
      }
    });
    return () => { active = false; };
  }, [patient, clinician, revision, refreshKey]);

  function submit(path, makeBody, method = "POST") {
    return async event => {
      event.preventDefault();
      if (busy) return;
      const form = event.currentTarget;
      const values = Object.fromEntries(new FormData(form));
      setBusy(true);
      try {
        await api(path, { method, body: makeBody(values) });
        if (method === "POST") {
          form.reset();
          if (path === "/orders/") setOrderType("lab");
        }
        setMessage({ ok: true, text: "Saved." });
        bump();
      } catch (err) { setMessage({ ok: false, text: errorText(err) }); }
      finally { setBusy(false); }
    };
  }
  async function submitOrder(event) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const v = Object.fromEntries(new FormData(form));
    if (orderType === "imaging") {
      const validationErr = validateImagingItems(imagingItems);
      if (validationErr) {
        setMessage({ ok: false, text: validationErr });
        return;
      }
    }
    setBusy(true);
    try {
      if (orderType === "imaging") {
        const apptId = v.appointment ? Number(v.appointment) : null;
        const desc = (v.description || "").trim();
        for (const item of imagingItems) {
          await api("/orders/", {
            method: "POST",
            body: {
              patient,
              order_type: "imaging",
              modality: item.modality,
              body_part: joinBodyParts(item.bodyParts),
              appointment: apptId,
              description: desc,
            },
          });
        }
        form.reset();
        setImagingItems([makeDefaultItem()]);
        setOrderType("lab");
        setMessage({ ok: true, text: imagingItems.length > 1 ? `Placed ${imagingItems.length} imaging orders.` : "Imaging order placed." });
      } else {
        await api("/orders/", {
          method: "POST",
          body: { patient, order_type: orderType, description: (v.description || "").trim() },
        });
        form.reset();
        setOrderType("lab");
        setMessage({ ok: true, text: "Saved." });
      }
      bump();
    } catch (err) {
      setMessage({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }
  async function updatePlanStatus(plan, status) {
    if (busy) return;
    const previous = plan.status;
    setBusy(true);
    setData(current => current ? {
      ...current,
      plans: current.plans.map(item => item.id === plan.id ? { ...item, status } : item),
    } : current);
    try {
      const updated = await api("/treatment-plans/" + plan.id + "/", { method: "PATCH", body: { status } });
      setData(current => current ? {
        ...current,
        plans: current.plans.map(item => item.id === plan.id ? updated : item),
      } : current);
      setMessage({ ok: true, text: "Saved." });
      onChanged?.();
    } catch (err) {
      setData(current => current ? {
        ...current,
        plans: current.plans.map(item => item.id === plan.id ? { ...item, status: previous } : item),
      } : current);
      setMessage({ ok: false, text: errorText(err) });
    } finally {
      setBusy(false);
    }
  }
  function visit(v) {
    const diagnoses = [];
    const primary = (v.code || "").trim();
    const secondary = (v.code2 || "").trim();
    if (primary) diagnoses.push({ icd10_code: primary, is_primary: true });
    if (secondary && secondary !== primary) diagnoses.push({ icd10_code: secondary, is_primary: false });
    return { patient, notes: v.notes, appointment: v.appointment || null,
      follow_up_recommendation: v.follow_up_recommendation.trim(),
      diagnoses_in: diagnoses,
      prescriptions_in: v.medication ? [{ medication: v.medication, dosage: v.dosage, frequency: v.frequency, duration: v.duration }] : [] };
  }
  const { visits: records = [], plans = [], orders = [] } = data || {};
  const visibleRecords = records.filter(record => {
    if (me.role === "patient" && filter !== "all") {
      const today = new Date();
      const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
      if (filter === "year") start.setMonth(0, 1);
      if (filter === "month") start.setDate(start.getDate() - 29);
      if (filter === "quarter") start.setDate(start.getDate() - 89);
      const date = new Date(visitDate(record));
      return date >= start && date <= today;
    }
    if (filter === "recommended") return Boolean(record.follow_up_recommendation);
    if (filter === "booked") return record.follow_up_appointment?.status === "scheduled";
    if (filter === "prescribed") return record.prescriptions.length > 0;
    return true;
  });

  if (followUp) return <FollowUpBooking me={me} record={followUp} onBack={() => setFollowUp(null)}
    onDone={text => {
      setFollowUp(null);
      setData(null);
      setMessage({ ok: true, text });
      setRevision(value => value + 1);
    }} />;

  return <>
    <Msg m={message} />
    {data && !embedded && <p><strong>{data.name}</strong> · {data.mrn}</p>}
    {data && <div className="tiles records-summary">
      {[
        ["Visits", records.length],
        ["Active treatment plans", plans.filter(plan => plan.status === "active").length],
        ["Orders awaiting results", orders.filter(order => order.status === "ordered").length],
      ].map(([label, count], index) => <div className={index === 0 ? "tile accent" : "tile"} key={label}>
        <div className="label">{label}</div><div className="value">{count}</div>
      </div>)}
    </div>}
    {clinician && <fieldset disabled={busy}>
      <legend>Clinical entries</legend>
      <form onSubmit={submit("/records/", visit)}>
        <h3>New visit</h3><label>Visit notes<textarea name="notes" rows={2} required /></label>
        <label>Primary ICD-10 code
          <input list="records-icd10-list" name="code" placeholder="C25.9" />
          <datalist id="records-icd10-list">
            {icdCodes.map(c => <option key={c.code} value={c.code}>{c.code} — {c.description}</option>)}
          </datalist>
        </label>
        <label>Secondary ICD-10 code (optional)
          <input list="records-icd10-list" name="code2" placeholder="e.g. Z51.11" />
        </label>
        <label className="records-appointment">Linked appointment (optional)
          <select name="appointment" aria-label="Linked appointment (optional)" disabled={!appointments?.length}>
            <option value="">{appointments?.length ? "No linked appointment" : "No eligible appointments"}</option>
            {appointments?.map(a => <option key={a.id} value={a.id}>{dateTime(a.start_time)} · {a.reason || "Visit"}</option>)}
          </select>
        </label>
        <label className="records-recommendation">Follow-up recommendation (optional)
          <textarea name="follow_up_recommendation" maxLength={500} rows={2} placeholder="e.g. Follow up in two weeks" />
        </label>
        <Field label="Medication" name="medication" /><Field label="Dose" name="dosage" />
        <Field label="Frequency" name="frequency" /><Field label="Duration" name="duration" />
        <button>Save visit</button>
      </form>
      <form onSubmit={submit("/treatment-plans/", v => ({ ...v, patient, end_date: v.end_date || null }))}>
        <h3>New treatment plan</h3><label>Type<select name="type">
          {["chemotherapy","radiotherapy","surgery","immunotherapy","other"].map(t => <option key={t}>{t}</option>)}
        </select></label>
        <Field label="Description" name="description" required />
        <Field label="Start date" name="start_date" type="date" required />
        <Field label="End date" name="end_date" type="date" /><button>Save plan</button>
      </form>
      <form className="records-order-form" onSubmit={submitOrder}>
        <h3>New order</h3>
        <label>Order type
          <select name="order_type" value={orderType} onChange={e => setOrderType(e.target.value)}>
            <option value="lab">Lab test</option>
            <option value="imaging">Imaging</option>
            <option value="other">Other</option>
          </select>
        </label>
        {orderType === "imaging" && <>
          <ImagingItemsEditor items={imagingItems} onChange={setImagingItems} disabled={busy} />
          <label className="records-appointment">Linked visit (optional)
            <select name="appointment" aria-label="Linked visit (optional)" disabled={!orderAppointments.length}>
              <option value="">{orderAppointments.length ? "No linked visit" : "No eligible visits"}</option>
              {orderAppointments.map(a => <option key={a.id} value={a.id}>{dateTime(a.start_time)} · {a.reason || "Visit"}</option>)}
            </select>
          </label>
        </>}
        <Field
          label={orderType === "imaging" ? "Clinical indication (optional)" : "Description"}
          name="description"
          placeholder={orderType === "imaging" ? "e.g. Staging CT chest with contrast" : ""}
          required={orderType !== "imaging"}
        />
        <button>
          {orderType === "imaging" && imagingItems.length > 1
            ? `Place ${imagingItems.length} imaging orders`
            : "Place order"}
        </button>
      </form>
    </fieldset>}
    {data && <>
      <div className="records-history-heading">
        <h3>Medical history</h3>
        <PrintPatientRecords name={data.name} mrn={data.mrn} records={records} plans={plans} orders={orders} />
      </div>
      <label>{me.role === "patient" ? "When was my visit?" : "Filter medical history"}
        <select value={filter} onChange={event => setFilter(event.target.value)}>
          {me.role === "patient" ? <>
            <option value="all">All dates</option>
            <option value="month">Last 30 days</option>
            <option value="quarter">Last 90 days</option>
            <option value="year">This year</option>
          </> : <>
            <option value="all">All visits</option>
            <option value="recommended">Follow-up recommended</option>
            <option value="booked">Follow-up scheduled</option>
            <option value="prescribed">With prescriptions</option>
          </>}
        </select>
      </label>
      <HistoryTable records={visibleRecords} empty={filter === "all" ? "No visits recorded." : "No visits match this filter."}
        onBook={me.role === "patient" ? setFollowUp : null} />
      <h3>Treatment plans</h3>
      <Table head={["Type","Description","Dates","Status"]} rows={plans.map(p =>
        <tr key={p.id}><td>{p.type}</td><td>{p.description}</td><td>{p.start_date} – {p.end_date || "ongoing"}</td>
          <td>{clinician ? <PlanStatusForm plan={p} busy={busy} onUpdate={updatePlanStatus} /> : p.status}</td></tr>)} />
      <h3>Orders and results</h3>
      <Table head={["Type","Description","Status","Results"]} rows={orders.map(o =>
        <tr key={o.id}>
          <td>{o.order_type}{o.modality && <small>{o.modality}{o.body_part ? ` · ${o.body_part}` : ""}</small>}</td>
          <td>{o.description || "—"}{o.appointment && <small>Appointment #{o.appointment}</small>}</td>
          <td>{o.status}</td>
          <td>
            {o.results.map(r => {
              const match = o.order_type === "imaging" ? /Study #(\d+)/.exec(r.result_text || "") : null;
              return (
                <p key={r.id}>
                  {r.result_text}
                  {match && onOpenStudy && (
                    <>
                      {" "}
                      <button type="button" className="sm primary" onClick={() => onOpenStudy(Number(match[1]))}>
                        Open scan
                      </button>
                    </>
                  )}
                </p>
              );
            })}
            {o.status === "ordered" && o.order_type === "imaging" && (
              <small className="hint">Awaiting DICOM scan upload</small>
            )}
            {clinician && o.status === "ordered" && o.order_type !== "imaging" && (
              <form onSubmit={submit("/orders/" + o.id + "/result/", v => v)}>
                <Field label="Lab / clinical result" name="result_text" placeholder="e.g. WBC 6.1 · normal" required />
                <button disabled={busy}>Save result</button>
              </form>
            )}
          </td>
        </tr>)} />
    </>}
  </>;
}

function StaffRecordsRedirect() {
  const [rawSelectedId] = useQueryState("patient", "");
  const selectedId = /^\d+$/.test(rawSelectedId) ? rawSelectedId : "";
  return <Navigate to={selectedId ? `/patients/${selectedId}?tab=records` : "/patients"} replace />;
}

function Records({ me }) {
  if (me.role !== "patient") return <StaffRecordsRedirect />;
  return <div className="records-page">
    <RecordsChart key={me.id} me={me} clinician={false} />
  </div>;
}

export default {
  id: "records",
  label: "Records",
  order: 30,
  roles: ["clinical", "admin", "patient"],
  nav: (me) => me.role === "patient",
  Component: Records,
};
