import { EmbeddedDicomViewer } from "../../shared/EmbeddedDicomViewer.jsx";
import { Msg, Table } from "../../shared/ui.jsx";
import { useQueryState } from "../../shared/url.js";

const MODALITY = { CT: "CT", MR: "MRI", PT: "PET", CR: "X-ray", US: "Ultrasound", OT: "Other" };

export function ImagingTab({ studies, error, onReload }) {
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

  const activeStudy =
    (selectedId && studies.find((s) => String(s.id) === String(selectedId))) ||
    studies[0] ||
    null;

  return (
    <>
      <div className="pc-section-head">
        <h3>Imaging studies &amp; embedded DICOM viewer ({studies.length})</h3>
        <span className="hint">Click any study to inspect it in the viewer</span>
      </div>

      <div className="pc-imaging-layout">
        <div>
          <Table
            head={["Date", "Modality", "Body part", "Series", "Visit", ""]}
            empty="No imaging studies registered for this patient yet."
            rows={studies.map((s) => {
              const isSelected = activeStudy?.id === s.id;
              return (
                <tr
                  key={s.id}
                  className={`pc-study-row${isSelected ? " pc-study-row-active" : ""}`}
                  onClick={() => setSelectedId(String(s.id))}
                >
                  <td><strong>{s.study_date}</strong></td>
                  <td><span className="pc-pill primary">{MODALITY[s.modality] || s.modality}</span></td>
                  <td>
                    {s.body_part || "—"}
                    {s.description && <div><small>{s.description}</small></div>}
                  </td>
                  <td>{s.series?.length || 0}</td>
                  <td>{s.appointment ? <small>Appt #{s.appointment}</small> : <small>—</small>}</td>
                  <td>
                    <button
                      type="button"
                      className={isSelected ? "primary sm" : "sm"}
                      onClick={(e) => { e.stopPropagation(); setSelectedId(String(s.id)); }}
                    >
                      {isSelected ? "Viewing" : "Open"}
                    </button>
                  </td>
                </tr>
              );
            })}
          />
        </div>

        <EmbeddedDicomViewer study={activeStudy} readOnly={false} />
      </div>
    </>
  );
}
