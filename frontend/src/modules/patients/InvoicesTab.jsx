import { Link } from "react-router-dom";
import { Badge, Msg, Table } from "../../shared/ui.jsx";
import { money } from "../billing/money.js";

const shortDate = (v) => (v ? new Date(v).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "—");

export function InvoicesTab({ invoices, error, onReload }) {
  if (error) {
    return (
      <div className="card">
        <Msg m={{ ok: false, text: error }} />
        <button type="button" onClick={onReload} style={{ marginTop: 10 }}>Try again</button>
      </div>
    );
  }
  if (!invoices) return <p className="hint">Loading invoices…</p>;

  const active = invoices.filter((i) => i.status !== "cancelled");
  const totalBilled = active.reduce((sum, i) => sum + Number(i.total_amount || 0), 0);
  const totalPaid = active.reduce((sum, i) => sum + Number(i.paid_amount || 0), 0);
  const outstanding = active
    .filter((i) => i.status === "pending")
    .reduce((sum, i) => sum + Math.max(0, Number(i.total_amount || 0) - Number(i.paid_amount || 0)), 0);

  return (
    <>
      <div className="pc-money-row">
        <div className="tile accent">
          <div className="label">Invoices</div>
          <div className="value">{invoices.length}</div>
        </div>
        <div className="tile">
          <div className="label">Total billed</div>
          <div className="value">{money(totalBilled)}</div>
        </div>
        <div className="tile">
          <div className="label">Collected</div>
          <div className="value">{money(totalPaid)}</div>
        </div>
        <div className="tile">
          <div className="label">Outstanding</div>
          <div className="value">{money(outstanding)}</div>
        </div>
      </div>

      <div className="pc-section-head">
        <h3>Billing history</h3>
        <Link to="/billing" className="hint">Open Billing module →</Link>
      </div>

      <Table
        head={["Invoice", "Issued", "Due", "Services", "ICD-10", "Total", "Paid", "Status", ""]}
        empty="No invoices recorded for this patient."
        rows={invoices.map((inv) => {
          const codes = [...new Set((inv.items || []).map((it) => it.icd10_code).filter(Boolean))];
          return (
            <tr key={inv.id}>
              <td><strong>{inv.invoice_number}</strong></td>
              <td>{shortDate(inv.issue_date)}</td>
              <td>{shortDate(inv.due_date)}</td>
              <td>
                {(inv.items || []).map((it) => it.service_name).join(", ") || "—"}
                {inv.visit?.reason && <div><small>{inv.visit.reason}</small></div>}
              </td>
              <td>{codes.length ? codes.join(", ") : "—"}</td>
              <td>{money(inv.total_amount)}</td>
              <td>{money(inv.paid_amount)}</td>
              <td><Badge s={inv.status} /></td>
              <td>
                <Link to={`/billing?receipt=${inv.id}`}>Receipt →</Link>
              </td>
            </tr>
          );
        })}
      />
    </>
  );
}
