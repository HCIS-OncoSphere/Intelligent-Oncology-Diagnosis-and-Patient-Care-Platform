// Owner: Sarah. Backend: integration/ (+ hl7_service/)
import { useState } from "react";
import { api } from "../../api.js";
import { Badge, Table, errorText, useList } from "../../shared/ui.jsx";

function Hl7ClientPanel({ onSent }) {
  const [patients] = useList("/patients/");
  const [orders] = useList("/orders/");
  const [mode, setMode] = useState("query");
  const [mrn, setMrn] = useState("");
  const [patientId, setPatientId] = useState("");
  const [orderId, setOrderId] = useState("");
  const [rawInput, setRawInput] = useState(
    "MSH|^~\\&|LAB|HOSPITAL|ONCOSPHERE|HOSPITAL|20261215120000||ORU^R01|TEST-IN-101|P|2.5\r" +
      "PID|1||MRN-1001^^^ONCOSPHERE^MR||Hassan^Omar||19850402|M\r" +
      "OBR|1|1||lab\r" +
      "OBX|1|TX|lab||WBC 6.4 | normal||||||F"
  );
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState("");

  const runQuery = async (e) => {
    e.preventDefault();
    const targetMrn = mrn.trim() || patients[0]?.mrn || "";
    if (!targetMrn) return setErr("Select a patient or enter an MRN.");
    setBusy(true); setErr(""); setResult(null);
    try {
      const res = await api("/hl7/messages/sync/", { method: "POST", body: { kind: "query", mrn: targetMrn } });
      setResult(res);
      onSent?.();
    } catch (x) {
      setErr(errorText(x));
    } finally {
      setBusy(false);
    }
  };

  const runSync = async (kind) => {
    setBusy(true); setErr(""); setResult(null);
    try {
      const body = kind === "patient"
        ? { kind: "patient", patient: patientId || patients[0]?.id }
        : { kind: "order", order: orderId || orders[0]?.id };
      const res = await api("/hl7/messages/sync/", { method: "POST", body });
      setResult({ ok: true, ack_code: res.message?.acks?.[0]?.ack_code || res.message?.status, ack_message: res.message?.raw_message, message: res.message });
      onSent?.();
    } catch (x) {
      setErr(errorText(x));
    } finally {
      setBusy(false);
    }
  };

  const runInbound = async (e) => {
    e.preventDefault();
    setBusy(true); setErr(""); setResult(null);
    try {
      const res = await api("/hl7/messages/receive/", { method: "POST", body: { raw_message: rawInput } });
      setResult(res);
      onSent?.();
    } catch (x) {
      setErr(errorText(x));
    } finally {
      setBusy(false);
    }
  };

  return (
    <details className="card" style={{ marginBottom: 14 }}>
      <summary style={{ cursor: "pointer", fontWeight: 600 }}>
        EMR HL7 Client &amp; Interoperability Exchange (QRY^A19, Sync, Inbound Receive)
      </summary>
      <div style={{ display: "flex", gap: 8, marginTop: 12, marginBottom: 12, flexWrap: "wrap" }}>
        {[
          ["query", "Query Patient Record (QRY^A19)"],
          ["sync", "Dispatch Outbound (ADT / ORM)"],
          ["receive", "Send Inbound HL7 (ORU / ADT)"],
        ].map(([k, label]) => (
          <button key={k} type="button" className={mode === k ? "primary" : ""} onClick={() => { setMode(k); setErr(""); setResult(null); }}>
            {label}
          </button>
        ))}
      </div>

      {mode === "query" && (
        <form onSubmit={runQuery} className="form-row">
          <label>
            Patient MRN
            <input
              list="hl7-mrns"
              value={mrn}
              onChange={(e) => setMrn(e.target.value)}
              placeholder={patients[0]?.mrn || "MRN-..."}
            />
            <datalist id="hl7-mrns">
              {patients.map((p) => (
                <option key={p.id} value={p.mrn}>{p.name} ({p.mrn})</option>
              ))}
            </datalist>
          </label>
          <button className="primary" disabled={busy}>Send QRY^A19</button>
        </form>
      )}

      {mode === "sync" && (
        <div className="form-row" style={{ alignItems: "flex-end" }}>
          <label>
            Patient (ADT^A08)
            <select value={patientId} onChange={(e) => setPatientId(e.target.value)}>
              {patients.map((p) => (
                <option key={p.id} value={p.id}>{p.name || "(Unnamed)"} · {p.mrn}</option>
              ))}
            </select>
          </label>
          <button type="button" className="primary" disabled={busy || !patients.length} onClick={() => runSync("patient")}>
            Sync ADT^A08
          </button>
          <label>
            Clinical Order (ORM^O01)
            <select value={orderId} onChange={(e) => setOrderId(e.target.value)}>
              {orders.map((o) => (
                <option key={o.id} value={o.id}>#{o.id} {o.order_type} · {o.description || o.status}</option>
              ))}
            </select>
          </label>
          <button type="button" disabled={busy || !orders.length} onClick={() => runSync("order")}>
            Sync ORM^O01
          </button>
        </div>
      )}

      {mode === "receive" && (
        <form onSubmit={runInbound}>
          <label style={{ display: "block", marginBottom: 8 }}>
            Raw HL7 v2.5 Message (e.g., ORU^R01 result or QRY^A19)
            <textarea
              rows={5}
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
              style={{ width: "100%", fontFamily: "monospace", fontSize: 12 }}
            />
          </label>
          <button className="primary" disabled={busy}>Transmit to EMR Receiver</button>
        </form>
      )}

      {err && <p className="msg err" style={{ marginTop: 10 }}>{err}</p>}

      {result && (
        <div style={{ marginTop: 12, padding: 10, borderRadius: 6, border: "1px solid #cbd5e1", background: "#f8fafc" }}>
          <div style={{ marginBottom: 6 }}>
            <strong>Response ({result.ack_code || "OK"})</strong>
            {result.data?.patient && (
              <span style={{ marginLeft: 10, fontSize: 13 }}>
                {result.data.patient.first} {result.data.patient.last} ({result.data.patient.mrn}) ·{" "}
                {result.data.diagnoses?.length || 0} diagnoses · {result.data.appointments?.length || 0} appointments ·{" "}
                {result.data.orders?.length || 0} orders
              </span>
            )}
          </div>
          {result.ack_message && (
            <pre style={{ margin: 0, padding: 8, background: "#fff", border: "1px solid #e2e8f0", fontSize: 12, whiteSpace: "pre-wrap" }}>
              {result.ack_message.replace(/\r/g, "\n")}
            </pre>
          )}
        </div>
      )}
    </details>
  );
}

function Hl7Log() {
  const [rows, load] = useList("/hl7/messages/");
  const [statusFilter, setStatusFilter] = useState("all");
  const [dirFilter, setDirFilter] = useState("all");
  const [typeFilter, setTypeFilter] = useState("all");
  const [selected, setSelected] = useState(null);
  const [msg, setMsg] = useState({ text: "", isError: false });

  const refresh = () => {
    setMsg({ text: "", isError: false });
    load();
  };

  const resend = (e, id) => {
    e.stopPropagation(); // prevent opening/closing row details when clicking Resend
    setMsg({ text: "", isError: false });
    api(`/hl7/messages/${id}/resend/`, { method: "POST" })
      .then((updated) => {
        setMsg({
          text: `Message resent (status: ${updated?.status || "sent"}).`,
          isError: false,
        });
        if (selected?.id === id && updated) setSelected(updated);
        load();
      })
      .catch((err) => {
        setMsg({
          text: err?.message || err?.detail || "Cannot resend message",
          isError: true,
        });
      });
  };

  const filtered = rows.filter((m) => {
    if (statusFilter !== "all" && m.status !== statusFilter) return false;
    if (dirFilter !== "all" && m.direction !== dirFilter) return false;
    if (typeFilter !== "all" && m.message_type !== typeFilter) return false;
    return true;
  });

  return (
    <>
      <Hl7ClientPanel onSent={load} />

      <div
        style={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: 12,
          marginBottom: 12,
        }}
      >
        <button onClick={refresh}>Refresh</button>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span>Direction:</span>
          <select value={dirFilter} onChange={(e) => setDirFilter(e.target.value)}>
            <option value="all">All</option>
            <option value="out">Outbound</option>
            <option value="in">Inbound</option>
          </select>
        </label>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span>Type:</span>
          <select value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
            <option value="all">All</option>
            {["ADT", "SIU", "ORM", "ORU", "QRY"].map((t) => (
              <option key={t} value={t}>{t}</option>
            ))}
          </select>
        </label>

        <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <span>Status:</span>
          <select
            value={statusFilter}
            onChange={(e) => {
              setStatusFilter(e.target.value);
              setMsg({ text: "", isError: false });
            }}
          >
            <option value="all">All ({rows.length})</option>
            <option value="acked">Sent / Acked</option>
            <option value="failed">Failed</option>
            <option value="queued">Queued</option>
            <option value="nacked">Nacked</option>
          </select>
        </label>

        {msg.text && (
          <span
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 8,
              color: msg.isError ? "#dc2626" : "#15803d",
              background: msg.isError ? "#fef2f2" : "#f0fdf4",
              border: `1px solid ${msg.isError ? "#fecaca" : "#bbf7d0"}`,
              padding: "4px 10px",
              borderRadius: 6,
              fontSize: 13,
            }}
          >
            <span>{msg.text}</span>
            <button
              type="button"
              onClick={() => setMsg({ text: "", isError: false })}
              style={{
                border: "none",
                background: "transparent",
                cursor: "pointer",
                fontWeight: "bold",
                padding: 0,
                color: "inherit",
              }}
              title="Dismiss message"
            >
              ×
            </button>
          </span>
        )}
      </div>

      <Table
        head={["Time", "Dir", "Type", "Patient MRN", "Status", "ACK"]}
        rows={filtered.map((m) => {
          const isSelected = selected?.id === m.id;
          return (
            <tr
              key={m.id}
              onClick={() => setSelected(isSelected ? null : m)}
              title="Click row to inspect Raw HL7 message"
              style={{
                cursor: "pointer",
                backgroundColor: isSelected ? "rgba(99, 102, 241, 0.08)" : undefined,
              }}
            >
              <td>{new Date(m.created_at).toLocaleString()}</td>
              <td><Badge s={m.direction === "in" ? "active" : "pending"} /> <small>{m.direction.toUpperCase()}</small></td>
              <td>
                {m.message_type}^{m.trigger_event}
              </td>
              <td>{m.patient_mrn || "—"}</td>
              <td>{m.status}</td>
              <td>
                {(m.acks || [])
                  .map((a) => a.ack_code + (a.error_text ? ` (${a.error_text})` : ""))
                  .join(", ")}{" "}
                {m.direction === "out" && ["queued", "failed"].includes(m.status) && (
                  <button onClick={(e) => resend(e, m.id)}>Resend</button>
                )}
              </td>
            </tr>
          );
        })}
        empty="No HL7 messages match this filter."
      />

      {selected && (
        <div
          style={{
            marginTop: 16,
            padding: 14,
            borderRadius: 8,
            border: "1px solid #cbd5e1",
            background: "#f8fafc",
            color: "#0f172a",
          }}
        >
          <div
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              marginBottom: 8,
            }}
          >
            <div>
              <strong>
                Raw HL7 ({selected.direction.toUpperCase()}) — {selected.message_type}^{selected.trigger_event}
              </strong>{" "}
              <small style={{ color: "#475569" }}>
                (Control ID: {selected.control_id} · Status: {selected.status})
              </small>
            </div>
            <button onClick={() => setSelected(null)}>Close</button>
          </div>

          {(selected.acks || []).some((a) => a.error_text) && (
            <p style={{ color: "#dc2626", margin: "0 0 8px", fontSize: 13 }}>
              <strong>ACK Error:</strong>{" "}
              {selected.acks
                .filter((a) => a.error_text)
                .map((a) => `${a.ack_code}: ${a.error_text}`)
                .join(" | ")}
            </p>
          )}

          <pre
            style={{
              margin: 0,
              padding: 10,
              borderRadius: 6,
              background: "#ffffff",
              border: "1px solid #e2e8f0",
              whiteSpace: "pre-wrap",
              wordBreak: "break-all",
              fontFamily: "monospace",
              fontSize: 13,
              lineHeight: 1.5,
            }}
          >
            {(selected.raw_text || selected.raw_message || "(No raw HL7 text recorded)").replace(
              /\r/g,
              "\n"
            )}
          </pre>
        </div>
      )}
    </>
  );
}

export default { id: "hl7", label: "HL7 log", order: 70, roles: ["clinical", "admin"], Component: Hl7Log };
