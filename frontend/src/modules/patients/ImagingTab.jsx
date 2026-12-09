import { Link } from "react-router-dom";
import { EmbeddedDicomViewer } from "../../shared/EmbeddedDicomViewer.jsx";
import { Icon } from "../../shared/Icon.jsx";
import { Badge, Msg, Table } from "../../shared/ui.jsx";
import { useQueryState } from "../../shared/url.js";

const MODALITY = { CT: "CT", MR: "MRI", PT: "PET", CR: "X-ray", US: "Ultrasound", OT: "Other" };
const fmtDate = (v) => (v ? new Date(v).toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" }) : "—");
const hasImages = (study) => (study?.series?.length || 0) > 0;

export function ImagingTab({
  studies,
  orders = [],
  error,
  canOpenViewer = true,
  onSyncForOrder = null,
  syncingOrderId = null,
  onReload,
}) {
  const [selectedId, setSelectedId] = useQueryState("study", "", { replace: true });

  if (error) {
    return (
      <div className="card">
        <Msg m={{ ok: false, text: error }} />
        <button type="button" onClick={onReload} style={{ marginTop: 10 }}>Try again</button>
      </div>
    );
  }
  if (!studies) return <p className="hint">Loading imaging studies…</p>;

  const pendingOrders = orders.filter((o) => o.order_type === "imaging" && o.status === "ordered");
  const defaultStudy = studies.find(hasImages) || studies[0] || null;
  const activeStudy =
    (selectedId && studies.find((s) => String(s.id) === String(selectedId))) ||
    defaultStudy;

  return (
    <>
      {pendingOrders.length > 0 && (
        <section className="card" style={{ marginBottom: 18 }}>
          <div className="pc-section-head">
            <div>
              <h3>Pending imaging orders ({pendingOrders.length})</h3>
              <span className="hint">Ordered from clinical visits · sync from Orthanc once scanned</span>
            </div>
            {onSyncForOrder && (
              <Link to="/orthanc-sync" className="hint">Need to upload DICOM files? Open Orthanc Sync →</Link>
            )}
          </div>
          <Table
            head={["Ordered", "Modality", "Body part", "Indication", "Visit", "Status", ...(onSyncForOrder ? [""] : [])]}
            empty="No pending imaging orders."
            rows={pendingOrders.map((o) => (
              <tr key={o.id}>
                <td>{fmtDate(o.ordered_at)}</td>
                <td>{o.modality ? <span className="pc-pill primary">{MODALITY[o.modality] || o.modality}</span> : "—"}</td>
                <td>{o.body_part || "—"}</td>
                <td>{o.description || "—"}</td>
                <td>{o.appointment ? <small>Appt #{o.appointment}</small> : <small>—</small>}</td>
                <td><Badge s={o.status} /></td>
                {onSyncForOrder && (
                  <td>
                    <button
                      type="button"
                      className="sm"
                      disabled={syncingOrderId != null}
                      onClick={() => onSyncForOrder(o)}
                    >
                      {syncingOrderId === o.id ? "Syncing…" : "Sync from Orthanc"}
                    </button>
                  </td>
                )}
              </tr>
            ))}
          />
        </section>
      )}

      <div className="pc-section-head">
        <h3>{canOpenViewer ? `Imaging studies & embedded DICOM viewer (${studies.length})` : `Imaging studies (${studies.length})`}</h3>
        <span className="hint">
          {canOpenViewer
            ? "Click any ready study to inspect it in the viewer"
            : "Read-only study status — clinical imaging and DICOM viewing are restricted to doctors"}
        </span>
      </div>

      <div className={canOpenViewer ? "pc-imaging-layout" : undefined}>
        <div>
          <Table
            head={["Date", "Modality", "Body part", "Status", "Visit", ...(canOpenViewer ? [""] : [])]}
            empty="No imaging studies registered for this patient yet."
            rows={studies.map((s) => {
              const isSelected = canOpenViewer && activeStudy?.id === s.id;
              const ready = hasImages(s);
              return (
                <tr
                  key={s.id}
                  className={canOpenViewer ? `pc-study-row${isSelected ? " pc-study-row-active" : ""}` : undefined}
                  onClick={canOpenViewer ? () => setSelectedId(String(s.id)) : undefined}
                >
                  <td><strong>{s.study_date}</strong></td>
                  <td><span className="pc-pill primary">{MODALITY[s.modality] || s.modality}</span></td>
                  <td>
                    {s.body_part || "—"}
                    {s.description && <div><small>{s.description}</small></div>}
                  </td>
                  <td>
                    {ready ? (
                      <span className="pc-pill ok">Ready</span>
                    ) : (
                      <span className="pc-pill warn">Awaiting scan</span>
                    )}
                  </td>
                  <td>{s.appointment ? <small>Appt #{s.appointment}</small> : <small>—</small>}</td>
                  {canOpenViewer && (
                    <td>
                      <button
                        type="button"
                        className={isSelected && ready ? "primary sm" : "sm"}
                        onClick={(e) => { e.stopPropagation(); setSelectedId(String(s.id)); }}
                      >
                        {ready ? (isSelected ? "Viewing" : "Open") : "Details"}
                      </button>
                    </td>
                  )}
                </tr>
              );
            })}
          />
        </div>

        {canOpenViewer && (activeStudy && !hasImages(activeStudy) ? (
          <div className="card" style={{ display: "flex", flexDirection: "column", justifyContent: "center", alignItems: "center", textAlign: "center", minHeight: 320, gap: 10 }}>
            <Icon name="image" size={34} />
            <h3 style={{ margin: 0 }}>
              {MODALITY[activeStudy.modality] || activeStudy.modality}
              {activeStudy.body_part ? ` · ${activeStudy.body_part}` : ""} ({activeStudy.study_date})
            </h3>
            <p style={{ margin: 0, maxWidth: 420 }}>
              <strong>Scan images have not been uploaded yet.</strong>
            </p>
            <p className="hint" style={{ margin: 0, maxWidth: 420 }}>
              Once the imaging team uploads the DICOM files or syncs this study from the scanner, the interactive viewer will open here automatically.
            </p>
          </div>
        ) : (
          <EmbeddedDicomViewer study={activeStudy} readOnly={false} />
        ))}
      </div>
    </>
  );
}
