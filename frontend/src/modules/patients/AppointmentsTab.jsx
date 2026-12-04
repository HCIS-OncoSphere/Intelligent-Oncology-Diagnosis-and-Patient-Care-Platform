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

export function AppointmentsTab({ appointments, studies = [], error, isAdmin, onOpenStudy, onReload }) {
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

  const now = Date.now();
  const filtered = appointments
    .filter((a) => {
      if (filter === "all") return true;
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
        {FILTERS.map(([key, label]) => (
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
        head={["Date & time", "Doctor", "Reason", "Status", "Imaging", ...(isAdmin ? ["Bill"] : [])]}
        empty={filter === "all" ? "No appointments for this patient yet." : "No appointments match this filter."}
        rows={filtered.map((a) => {
          const linked = studiesByAppt[a.id] || [];
          return (
            <tr key={a.id}>
              <td>
                <strong>{fmtDay(a.start_time)}</strong>
                <div><small>{fmtTime(a.start_time)}–{fmtTime(a.end_time)}</small></div>
              </td>
              <td>{a.doctor_name}</td>
              <td>{a.reason || "—"}</td>
              <td><Badge s={a.status} /></td>
              <td>
                {linked.length ? (
                  linked.map((s) => (
                    <button key={s.id} type="button" className="sm" onClick={() => onOpenStudy?.(s.id)}>
                      View {s.modality}
                    </button>
                  ))
                ) : (
                  <small>—</small>
                )}
              </td>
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
