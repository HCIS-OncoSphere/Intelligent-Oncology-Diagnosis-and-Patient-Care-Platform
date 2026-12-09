// Owner: Amira (Phase 3, F16). Clinician workspace: unified patient chart with tabs for
// records, appointments, imaging (with embedded DICOM viewer), AI reports, and invoices.
import { useEffect, useState } from "react";
import { Link, Route, Routes, useParams, useSearchParams } from "react-router-dom";
import { api } from "../../api.js";
import { Avatar } from "../../shared/Avatar.jsx";
import { Icon } from "../../shared/Icon.jsx";
import { OrderImagingDialog } from "../../shared/OrderImagingDialog.jsx";
import { Msg, errorText } from "../../shared/ui.jsx";
import { useQueryState } from "../../shared/url.js";
import { AiReportsTab } from "./AiReportsTab.jsx";
import { AppointmentsTab } from "./AppointmentsTab.jsx";
import { ImagingTab } from "./ImagingTab.jsx";
import { InvoicesTab } from "./InvoicesTab.jsx";
import { RecordsChart } from "../records/index.jsx";
import "./patients.css";

const GENDER = { M: "Male", F: "Female", O: "Other" };
const TABS = [
  { id: "records", label: "Records", icon: "clipboard" },
  { id: "appointments", label: "Appointments", icon: "calendar" },
  { id: "imaging", label: "Imaging", icon: "image" },
  { id: "ai", label: "AI reports", icon: "activity" },
  { id: "invoices", label: "Invoices", icon: "receipt" },
];

function ageFromDob(dob) {
  if (!dob) return null;
  const d = new Date(dob);
  if (Number.isNaN(d.getTime())) return null;
  const now = new Date();
  let age = now.getFullYear() - d.getFullYear();
  const m = now.getMonth() - d.getMonth();
  if (m < 0 || (m === 0 && now.getDate() < d.getDate())) age -= 1;
  return age >= 0 ? age : null;
}

function PatientDirectory() {
  const [patients, setPatients] = useState(null);
  const [err, setErr] = useState(null);
  const [query, setQuery] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    setErr(null);
    api("/patients/")
      .then((rows) => { if (active) setPatients(Array.isArray(rows) ? rows : rows?.results || []); })
      .catch((e) => { if (active) setErr({ ok: false, text: errorText(e) }); });
    return () => { active = false; };
  }, [attempt]);

  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (patients || []).filter((p) => {
    if (!terms.length) return true;
    const hay = [p.name, p.mrn, p.cancer_type, p.cancer_stage, p.phone, p.email].filter(Boolean).join(" ").toLowerCase();
    return terms.every((t) => hay.includes(t));
  });

  return (
    <>
      <div className="pc-dir-head">
        <div>
          <h2 style={{ marginBottom: 4 }}>Patients</h2>
          <p className="hint" style={{ margin: 0 }}>
            Open any patient&apos;s unified chart for records, appointments, imaging, AI reports, and invoices.
          </p>
        </div>
        <div className="pc-search">
          <input
            type="search"
            aria-label="Search patients"
            placeholder="Search by name, MRN, or cancer type…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      </div>

      {err ? (
        <div className="card">
          <Msg m={err} />
          <button type="button" onClick={() => setAttempt((n) => n + 1)} style={{ marginTop: 10 }}>Try again</button>
        </div>
      ) : patients === null ? (
        <p className="hint">Loading patients…</p>
      ) : !matches.length ? (
        <div className="card">
          <p className="hint" style={{ margin: 0 }}>
            {patients.length ? "No patients match that search." : "No patients are registered yet."}
          </p>
        </div>
      ) : (
        <>
          <p className="hint" style={{ marginBottom: 12 }}>
            Showing {matches.length} of {patients.length} patient{patients.length === 1 ? "" : "s"}
          </p>
          <div className="pc-dir-grid">
            {matches.map((p) => {
              const name = p.name?.trim() || "(Unnamed patient)";
              const age = ageFromDob(p.date_of_birth);
              return (
                <Link key={p.id} to={`/patients/${p.id}`} className="pc-patient-card">
                  <div className="pc-patient-top">
                    <Avatar name={name} size={42} seed={p.id} />
                    <div>
                      <strong>{name}</strong>
                      <small>{p.mrn}</small>
                    </div>
                  </div>
                  <div className="pc-patient-meta">
                    {p.cancer_type && <span className="pc-pill accent">{p.cancer_type}</span>}
                    {p.cancer_stage && <span className="pc-pill primary">Stage {p.cancer_stage}</span>}
                    {age != null && <span className="pc-pill">{age} yrs</span>}
                    {p.gender && <span className="pc-pill">{GENDER[p.gender] || p.gender}</span>}
                  </div>
                  <div className="pc-patient-foot">
                    <span>{p.phone || p.email || "No contact info"}</span>
                    <span className="pc-open-link">Open chart <Icon name="arrowRight" size={15} /></span>
                  </div>
                </Link>
              );
            })}
          </div>
        </>
      )}
    </>
  );
}

function PatientChart({ me }) {
  const { patientId } = useParams();
  const [, setSearchParams] = useSearchParams();
  const isAdmin = me.role === "admin";
  const visibleTabs = isAdmin ? TABS.filter((t) => t.id !== "ai" && t.id !== "imaging") : TABS;
  const [rawTab, setTab] = useQueryState("tab", "records");
  const tab = visibleTabs.some((t) => t.id === rawTab) ? rawTab : "records";

  const [patient, setPatient] = useState(null);
  const [patientErr, setPatientErr] = useState(null);

  const [chart, setChart] = useState(null);

  const [appointments, setAppointments] = useState(null);
  const [apptsErr, setApptsErr] = useState(null);

  const [studies, setStudies] = useState(null);
  const [studiesErr, setStudiesErr] = useState(null);

  const [aiReports, setAiReports] = useState(null);
  const [cdssAvailable, setCdssAvailable] = useState(true);

  const [invoices, setInvoices] = useState(null);
  const [invoicesErr, setInvoicesErr] = useState(null);

  const [rev, setRev] = useState(0);
  const reload = () => setRev((n) => n + 1);
  const [imagingModal, setImagingModal] = useState(null);
  const [syncingOrderId, setSyncingOrderId] = useState(null);
  const [actionMsg, setActionMsg] = useState(null);
  const [myDoctorId, setMyDoctorId] = useState(null);
  const canOrder = me.role === "clinical";

  const syncOrderFromOrthanc = async (order) => {
    if (syncingOrderId != null || !patient?.mrn) return;
    setSyncingOrderId(order.id);
    setActionMsg(null);
    try {
      const synced = await api("/imaging/studies/sync/", {
        method: "POST",
        body: {
          mrn: patient.mrn,
          ...(order.appointment ? { appointment: Number(order.appointment) } : {}),
          order_id: Number(order.id),
        },
      });
      const list = Array.isArray(synced) ? synced : synced ? [synced] : [];
      const count = list.length;
      setActionMsg({
        ok: true,
        text: `Synced ${count} DICOM ${count === 1 ? "study" : "studies"} from Orthanc · order updated.`,
      });
      reload();
      if (list[0]?.id) openStudyInViewer(list[0].id);
    } catch (err) {
      setActionMsg({ ok: false, text: errorText(err) });
    } finally {
      setSyncingOrderId(null);
    }
  };

  useEffect(() => {
    if (!canOrder) { setMyDoctorId(null); return; }
    let active = true;
    api("/doctors/")
      .then((rows) => {
        if (!active) return;
        const list = Array.isArray(rows) ? rows : rows?.results || [];
        setMyDoctorId(list.find((d) => d.is_me)?.id ?? null);
      })
      .catch(() => { if (active) setMyDoctorId(null); });
    return () => { active = false; };
  }, [canOrder]);

  const validId = /^\d+$/.test(patientId || "");

  useEffect(() => {
    if (!validId) {
      setPatient(null);
      setPatientErr("Invalid patient ID.");
      return;
    }
    let active = true;
    setPatient(null); setPatientErr(null);
    setChart(null);
    setAppointments(null); setApptsErr(null);
    setStudies(null); setStudiesErr(null);
    setAiReports(null); setCdssAvailable(true);
    setInvoices(null); setInvoicesErr(null);

    api(`/patients/${patientId}/`)
      .then((d) => { if (active) setPatient(d); })
      .catch((e) => { if (active) setPatientErr(errorText(e)); });

    api(`/records/chart/?patient=${patientId}`)
      .then((d) => { if (active) setChart(d); })
      .catch(() => {});

    api(`/appointments/?patient=${patientId}`)
      .then((d) => { if (active) setAppointments(Array.isArray(d) ? d : d?.results || []); })
      .catch((e) => { if (active) setApptsErr(errorText(e)); });

    if (!isAdmin) {
      api(`/imaging/studies/?patient=${patientId}`)
        .then((d) => { if (active) setStudies(Array.isArray(d) ? d : d?.results || []); })
        .catch((e) => { if (active) setStudiesErr(errorText(e)); });
    } else {
      setStudies([]);
    }

    api(`/invoices/?patient=${patientId}`)
      .then((d) => { if (active) setInvoices(Array.isArray(d) ? d : d?.results || []); })
      .catch((e) => { if (active) setInvoicesErr(errorText(e)); });

    if (!isAdmin) {
      // CDSS backend app is clinician-only in the chart; degrade gracefully on 404
      api(`/cdss/reports/?patient=${patientId}`)
        .then((d) => {
          if (!active) return;
          setCdssAvailable(true);
          setAiReports(Array.isArray(d) ? d : d?.results || []);
        })
        .catch(() => {
          if (!active) return;
          setCdssAvailable(false);
          setAiReports([]);
        });
    } else {
      setAiReports([]);
    }

    return () => { active = false; };
  }, [patientId, validId, isAdmin, rev]);

  const openStudyInViewer = (studyId) => {
    setSearchParams((cur) => {
      const next = new URLSearchParams(cur);
      next.set("tab", "imaging");
      next.set("study", String(studyId));
      return next;
    });
  };

  if (patientErr) {
    return (
      <>
        <Link to="/patients" className="pc-back">← Back to patients</Link>
        <div className="card">
          <Msg m={{ ok: false, text: patientErr }} />
        </div>
      </>
    );
  }

  const name = patient?.name?.trim() || chart?.name || `Patient #${patientId}`;
  const age = ageFromDob(patient?.date_of_birth);
  const counts = {
    records: chart ? (chart.visits?.length || 0) : null,
    appointments: appointments ? appointments.length : null,
    imaging: studies ? studies.length : null,
    ai: cdssAvailable && aiReports ? aiReports.length : null,
    invoices: invoices ? invoices.length : null,
  };

  return (
    <>
      <Link to="/patients" className="pc-back">← All patients</Link>

      {!patient ? (
        <section className="card pc-header skeleton pc-header-skeleton" aria-busy="true" aria-label="Loading patient summary" />
      ) : (
        <section className="card pc-header" aria-label="Patient summary">
          <div className="pc-header-id">
            <Avatar name={name} size={56} seed={Number(patientId) || 1} />
            <div>
              <h2>{name}</h2>
              <div className="pc-patient-meta">
                <span className="pc-pill primary">{patient.mrn}</span>
                {patient.cancer_type && <span className="pc-pill accent">{patient.cancer_type}</span>}
                {patient.cancer_stage && <span className="pc-pill">Stage {patient.cancer_stage}</span>}
              </div>
            </div>
          </div>

          <div className="pc-header-facts">
            <div>
              <span className="pc-fact-label">Demographics</span>
              <span className="pc-fact-val">
                {[
                  patient.gender ? (GENDER[patient.gender] || patient.gender) : null,
                  age != null ? `${age} yrs` : null,
                  patient.blood_type || null,
                ].filter(Boolean).join(" · ") || "—"}
              </span>
            </div>
            <div>
              <span className="pc-fact-label">Date of birth</span>
              <span className="pc-fact-val">{patient.date_of_birth || "—"}</span>
            </div>
            <div>
              <span className="pc-fact-label">Contact</span>
              <span className="pc-fact-val">{patient.phone || patient.email || "—"}</span>
            </div>
            <div>
              <span className="pc-fact-label">Emergency contact</span>
              <span className="pc-fact-val">
                {[patient.emergency_contact, patient.emergency_contact_phone].filter(Boolean).join(" · ") || "—"}
              </span>
            </div>
          </div>
        </section>
      )}

      <nav className="pc-tabs" role="tablist" aria-label="Patient chart sections">
        {visibleTabs.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className={`pc-tab${tab === t.id ? " active" : ""}`}
            onClick={() => setTab(t.id)}
          >
            <Icon name={t.icon} size={17} />
            <span>{t.label}</span>
            {counts[t.id] != null && <span className="pc-tab-badge">{counts[t.id]}</span>}
          </button>
        ))}
      </nav>

      <Msg m={actionMsg} />

      {imagingModal && (
        <OrderImagingDialog
          appointment={imagingModal.appointment || null}
          patient={patient || { id: Number(patientId), name, mrn: chart?.mrn || "" }}
          orderId={imagingModal.orderId || null}
          canOrder={canOrder}
          initialMode={imagingModal.initialMode || null}
          initialValues={imagingModal.initialValues || null}
          onClose={() => setImagingModal(null)}
          onDone={(text, payload) => {
            setImagingModal(null);
            setActionMsg({ ok: true, text });
            reload();
            if (!isAdmin && payload?.kind === "study" && payload.data?.id && tab === "imaging") {
              openStudyInViewer(payload.data.id);
            }
          }}
        />
      )}

      {tab === "records" && (
        <div className="records-page">
          <RecordsChart
            key={patientId}
            me={me}
            patient={Number(patientId)}
            clinician={canOrder}
            embedded
            refreshKey={rev}
            onChanged={reload}
            onOpenStudy={isAdmin ? null : openStudyInViewer}
          />
        </div>
      )}
      {tab === "appointments" && (
        <AppointmentsTab
          appointments={appointments}
          studies={studies || []}
          orders={chart?.orders || []}
          error={apptsErr}
          isAdmin={isAdmin}
          canOrder={canOrder}
          myDoctorId={myDoctorId}
          onOpenStudy={isAdmin ? null : openStudyInViewer}
          onOrderImaging={canOrder ? (appt) => { setActionMsg(null); setImagingModal({ appointment: appt }); } : null}
          onReload={reload}
        />
      )}
      {!isAdmin && tab === "imaging" && (
        <ImagingTab
          studies={studies}
          orders={chart?.orders || []}
          error={studiesErr}
          canOpenViewer={!isAdmin}
          onSyncForOrder={canOrder && patient?.mrn ? syncOrderFromOrthanc : null}
          syncingOrderId={syncingOrderId}
          onReload={reload}
        />
      )}
      {!isAdmin && tab === "ai" && (
        <AiReportsTab
          reports={aiReports}
          studies={studies || []}
          cdssAvailable={cdssAvailable}
          onOpenStudy={openStudyInViewer}
          onReload={reload}
        />
      )}
      {tab === "invoices" && <InvoicesTab invoices={invoices} error={invoicesErr} onReload={reload} />}
    </>
  );
}

function PatientsModule({ me }) {
  return (
    <Routes>
      <Route index element={<PatientDirectory />} />
      <Route path=":patientId" element={<PatientChart me={me} />} />
    </Routes>
  );
}

export default {
  id: "patients",
  label: "Patient Chart",
  description: "Unified clinician workspace: records, appointments, imaging, AI reports and invoices.",
  order: 15,
  roles: ["clinical", "admin"],
  Component: PatientsModule,
};
