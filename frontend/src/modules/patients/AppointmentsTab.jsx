import { useState } from "react";
import { Link } from "react-router-dom";
import { Badge, Msg, Table } from "../../shared/ui.jsx";
import { money } from "../billing/money.js";

const FILTERS = [
  ["all", "All"],
  ["upcoming", "Upcoming"],
  ["scheduled", "Scheduled"],
  ["completed", "Completed"],
  ["cancelled", "Cancelled"],
  ["no_show", "No-show"],
];

const fmtDay = (iso) => new Date(iso).toLocaleDateString([], { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const fmtTime = (iso) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

export function AppointmentsTab({
  appointments,
  studies = [],
  orders = [],
  error,
  isAdmin,
  canOrder,
  myDoctorId = null,
  onOpenStudy,
  onOrderImaging,
  onReload,
}) {
  const [filter, setFilter] = useState("all");

  if (error) {
    return (
      <div className="card">
        <Msg m={{ ok: false, text: error }} />
        <button type="button" onClick={onReload} style={{ marginTop: 10 }}>Try again</button>
      </div>
    );
  }
  if (!appointments) return <p className="hint">Loading appointments…</p>;

  const studiesByAppt = studies.reduce((acc, s) => {
    if (s.appointment) (acc[s.appointment] ||= []).push(s);
    return acc;
  }, {});

  const ordersByAppt = orders
    .filter((o) => o.order_type === "imaging" && o.appointment)
    .reduce((acc, o) => {
      (acc[o.appointment] ||= []).push(o);
      return acc;
    }, {});

  const filterOptions = myDoctorId != null
    ? [["all", "All"], ["mine", "My visits"], ...FILTERS.slice(1)]
    : FILTERS;

  const now = Date.now();
  const filtered = appointments
    .filter((a) => {
      if (filter === "all") return true;
      if (filter === "mine") return myDoctorId != null && a.doctor === myDoctorId;
      if (filter === "upcoming") return a.status === "scheduled" && new Date(a.start_time).getTime() >= now;
      return a.status === filter;
    })
    .slice()
    .sort((a, b) => new Date(b.start_time) - new Date(a.start_time));

  return (
    <>
      <div className="pc-section-head">
        <h3>Appointments ({filtered.length})</h3>
        <Link to="/appointments" className="hint">Open clinic schedule →</Link>
      </div>

      <div className="segmented" role="group" aria-label="Filter appointments">
        {filterOptions.map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={filter === key ? "active" : ""}
            onClick={() => setFilter(key)}
          >
            {label}
          </button>
        ))}
      </div>

      <Table
        head={["Date & time", "Doctor", "Reason", "Status", ...(isAdmin ? ["Bill"] : ["Imaging"])]}
        empty={filter === "all" ? "No appointments for this patient yet." : "No appointments match this filter."}
        rows={filtered.map((a) => {
          const linkedStudies = studiesByAppt[a.id] || [];
          const linkedOrders = ordersByAppt[a.id] || [];
          const isMine = myDoctorId != null && a.doctor === myDoctorId;
          const canActOnVisit = Boolean(onOrderImaging) && a.status !== "cancelled" && a.status !== "no_show" && (!canOrder || isMine);
          return (
            <tr key={a.id}>
              <td>
                <strong>{fmtDay(a.start_time)}</strong>
                <div><small>{fmtTime(a.start_time)}–{fmtTime(a.end_time)}</small></div>
              </td>
              <td>
                {a.doctor_name}
                {isMine && <>{" "}<span className="pc-pill primary">My visit</span></>}
              </td>
              <td>{a.reason || "—"}</td>
              <td><Badge s={a.status} /></td>
              {!isAdmin && (
                <td>
                  <div className="pc-visit-imaging">
                    {linkedStudies.map((s) => (
                      onOpenStudy ? (
                        <button key={`st-${s.id}`} type="button" className="sm primary" onClick={() => onOpenStudy(s.id)}>
                          View {s.modality}
                        </button>
                      ) : (
                        <span key={`st-${s.id}`} className="pc-pill primary">
                          {s.modality}{s.body_part ? ` · ${s.body_part}` : ""}
                        </span>
                      )
                    ))}
                    {linkedOrders.map((o) => {
                      const label = [o.modality, o.body_part].filter(Boolean).join(" ") || o.description || "Imaging";
                      return (
                        <span key={`ord-${o.id}`} className="pc-pill" title={o.description || label}>
                          <Badge s={o.status} /> {label}
                        </span>
                      );
                    })}
                    {canActOnVisit ? (
                      <button type="button" className="sm" onClick={() => onOrderImaging(a)}>
                        {canOrder ? "Order imaging" : "Link scan"}
                      </button>
                    ) : (!linkedStudies.length && !linkedOrders.length ? <small>—</small> : null)}
                  </div>
                </td>
              )}
              {isAdmin && (
                <td>
                  {a.bill ? (
                    <Link to={`/billing?receipt=${a.bill.invoice}`}>
                      {a.bill.number} · {money(a.bill.total)} <Badge s={a.bill.status} />
                    </Link>
                  ) : (
                    <small>—</small>
                  )}
                </td>
              )}
            </tr>
          );
        })}
      />
    </>
  );
}
