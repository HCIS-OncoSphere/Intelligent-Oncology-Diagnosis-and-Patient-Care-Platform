// Direct DICOM Upload to Orthanc + Live Orthanc-to-Patient Sync Inbox (Clinical & Admin staff)
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../../api.js";
import { ConfirmDialog } from "../../shared/ConfirmDialog.jsx";
import { Icon } from "../../shared/Icon.jsx";
import { Msg, Table, errorText, useList } from "../../shared/ui.jsx";
import "./orthanc-sync.css";

const CHUNK_SIZE = 20;

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let idx = 0;
  let val = bytes;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx += 1;
  }
  return `${val.toFixed(val >= 10 || idx === 0 ? 0 : 1)} ${units[idx]}`;
}

function formatApptLabel(a) {
  const dt = a.start_time ? new Date(a.start_time) : null;
  const when = dt && !Number.isNaN(dt.getTime())
    ? dt.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })
    : "";
  return [when, a.doctor_name ? `Dr. ${a.doctor_name}` : "", a.reason || a.status]
    .filter(Boolean)
    .join(" · ");
}

function UploadToOrthanc({ patients, appointments, canOpen, onUploaded }) {
  const [patientId, setPatientId] = useState("");
  const [appointmentId, setAppointmentId] = useState("");
  const [bodyPart, setBodyPart] = useState("");
  const [description, setDescription] = useState("");
  const [files, setFiles] = useState([]);
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [msg, setMsg] = useState(null);
  const [result, setResult] = useState(null);

  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);

  const selectedPatient = useMemo(
    () => patients.find((p) => String(p.id) === String(patientId)) || null,
    [patients, patientId]
  );

  const patientAppointments = useMemo(
    () => appointments.filter((a) => String(a.patient) === String(patientId)),
    [appointments, patientId]
  );

  useEffect(() => {
    setAppointmentId("");
  }, [patientId]);

  const totalSize = useMemo(
    () => files.reduce((acc, f) => acc + (f.size || 0), 0),
    [files]
  );

  const addFiles = (fileList) => {
    const incoming = Array.from(fileList || []).filter((f) => f.size > 0);
    if (!incoming.length) return;
    setFiles((prev) => {
      const seen = new Set(prev.map((f) => `${f.webkitRelativePath || f.name}:${f.size}:${f.lastModified}`));
      const next = [...prev];
      for (const f of incoming) {
        const key = `${f.webkitRelativePath || f.name}:${f.size}:${f.lastModified}`;
        if (!seen.has(key)) {
          seen.add(key);
          next.push(f);
        }
      }
      return next;
    });
    setMsg(null);
  };

  const handleDrop = (e) => {
    e.preventDefault();
    setDragOver(false);
    addFiles(e.dataTransfer?.files);
  };

  const handleUpload = async (e) => {
    e.preventDefault();
    if (uploading) return;
    if (!patientId) {
      setMsg({ ok: false, text: "Choose a patient first so the DICOM files are tagged with their MRN." });
      return;
    }
    if (!files.length) {
      setMsg({ ok: false, text: "Select at least one DICOM (.dcm) file, scan folder, or .zip archive." });
      return;
    }

    setUploading(true);
    setMsg(null);
    setResult(null);

    // Build upload batches: zip archives go one-by-one, individual slices go in chunks of CHUNK_SIZE.
    const batches = [];
    const regular = [];
    for (const f of files) {
      if (f.name.toLowerCase().endsWith(".zip")) {
        batches.push([f]);
      } else {
        regular.push(f);
      }
    }
    for (let i = 0; i < regular.length; i += CHUNK_SIZE) {
      batches.push(regular.slice(i, i + CHUNK_SIZE));
    }

    setProgress({ done: 0, total: files.length });

    let uploadedInstances = 0;
    let skippedFiles = 0;
    const failedFiles = [];
    const studyMap = new Map();
    let processedFiles = 0;

    try {
      for (const batch of batches) {
        const fd = new FormData();
        fd.append("patient", patientId);
        if (appointmentId) fd.append("appointment", appointmentId);
        if (bodyPart.trim()) fd.append("body_part", bodyPart.trim());
        if (description.trim()) fd.append("description", description.trim());
        for (const f of batch) {
          fd.append("files", f, f.name);
        }

        const res = await api("/imaging/orthanc-studies/upload/", { method: "POST", body: fd });
        uploadedInstances += res.uploaded_instances || 0;
        skippedFiles += res.skipped_files || 0;
        if (Array.isArray(res.failed_files)) failedFiles.push(...res.failed_files);
        for (const st of res.studies || []) {
          studyMap.set(st.id, st);
        }
        processedFiles += batch.length;
        setProgress({ done: processedFiles, total: files.length });
      }

      const linkedStudies = Array.from(studyMap.values());
      setResult({
        uploadedInstances,
        skippedFiles,
        failedFiles,
        studies: linkedStudies,
        patient: selectedPatient,
      });
      setMsg({
        ok: true,
        text: `Uploaded ${uploadedInstances} DICOM slice${uploadedInstances === 1 ? "" : "s"} to Orthanc and linked ${linkedStudies.length} ${linkedStudies.length === 1 ? "study" : "studies"} to ${selectedPatient?.name || selectedPatient?.mrn}.`,
      });
      setFiles([]);
      setBodyPart("");
      setDescription("");
      if (fileInputRef.current) fileInputRef.current.value = "";
      if (folderInputRef.current) folderInputRef.current.value = "";
      await onUploaded();
    } catch (err) {
      setMsg({ ok: false, text: errorText(err) });
    } finally {
      setUploading(false);
    }
  };

  const pct = progress.total ? Math.round((progress.done / progress.total) * 100) : 0;

  return (
    <form className="card os-upload-card" onSubmit={handleUpload}>
      <div className="os-head-row">
        <div>
          <h3>
            <Icon name="upload" size={18} />
            Upload DICOM directly to Orthanc &amp; link to patient
          </h3>
          <p className="hint">
            Every uploaded slice is automatically stamped with the patient&apos;s MRN &amp; name, stored in Orthanc, and linked in OncoSphere — no need to open Orthanc&apos;s upload page.
          </p>
        </div>
      </div>

      <div className="os-form-grid">
        <label>
          1. Select patient *
          <select value={patientId} onChange={(e) => setPatientId(e.target.value)} disabled={uploading} required>
            <option value="">Choose a patient…</option>
            {patients.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name || "(no name)"} · {p.mrn}
              </option>
            ))}
          </select>
        </label>
      </div>

      <details className="os-optional">
        <summary>Optional overrides (date, modality, description &amp; body part are read automatically from DICOM)</summary>
        <div className="os-form-grid" style={{ marginBottom: 0 }}>
          <label>
            Link to appointment
            <select
              value={appointmentId}
              onChange={(e) => setAppointmentId(e.target.value)}
              disabled={uploading || !patientId || !patientAppointments.length}
            >
              <option value="">
                {!patientId
                  ? "Select a patient first"
                  : patientAppointments.length
                  ? "None"
                  : "No appointments for this patient"}
              </option>
              {patientAppointments.map((a) => (
                <option key={a.id} value={a.id}>
                  {formatApptLabel(a)}
                </option>
              ))}
            </select>
          </label>

          <label>
            Body part override
            <input
              type="text"
              placeholder="Auto-read from DICOM"
              value={bodyPart}
              onChange={(e) => setBodyPart(e.target.value)}
              disabled={uploading}
            />
          </label>

          <label>
            Description override
            <input
              type="text"
              placeholder="Auto-read from DICOM"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              disabled={uploading}
            />
          </label>
        </div>
      </details>

      {selectedPatient && (
        <div className="os-patient-pill">
          <Icon name="user" size={15} />
          <span>DICOM tags will be stamped as</span>
          <code>PatientID: {selectedPatient.mrn}</code>
          <span>· {selectedPatient.name || "(no name)"}</span>
        </div>
      )}

      <div
        className={`os-dropzone${dragOver ? " over" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={handleDrop}
      >
        <div className="os-drop-icon">
          <Icon name="upload" size={22} />
        </div>
        <strong>Drop DICOM files (`.dcm`) or a `.zip` archive here</strong>
        <p className="hint" style={{ marginTop: 4 }}>
          Or pick individual slices, a `.zip` archive, or a whole CT/MRI folder (non-DICOM files are skipped automatically).
        </p>

        <div className="os-drop-actions">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".dcm,.dicom,.zip,application/dicom,application/zip"
            style={{ display: "none" }}
            onChange={(e) => addFiles(e.target.files)}
            disabled={uploading}
          />
          <input
            ref={folderInputRef}
            type="file"
            multiple
            webkitdirectory=""
            directory=""
            style={{ display: "none" }}
            onChange={(e) => addFiles(e.target.files)}
            disabled={uploading}
          />
          <button
            type="button"
            className="with-icon"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading}
          >
            <Icon name="image" size={16} />
            Choose DICOM / ZIP files
          </button>
          <button
            type="button"
            className="with-icon"
            onClick={() => folderInputRef.current?.click()}
            disabled={uploading}
          >
            <Icon name="layers" size={16} />
            Choose scan folder
          </button>
        </div>

        {files.length > 0 && (
          <div className="os-file-summary">
            <div>
              <strong>{files.length}</strong> {files.length === 1 ? "file" : "files"} ready ({formatBytes(totalSize)})
              {files.length <= 3 && (
                <small style={{ display: "block" }}>{files.map((f) => f.name).join(", ")}</small>
              )}
            </div>
            <button
              type="button"
              className="sm ghost"
              onClick={() => {
                setFiles([]);
                if (fileInputRef.current) fileInputRef.current.value = "";
                if (folderInputRef.current) folderInputRef.current.value = "";
              }}
              disabled={uploading}
            >
              Clear files
            </button>
          </div>
        )}
      </div>

      {uploading && (
        <div className="os-progress-wrap" role="status">
          <div className="os-progress-meta">
            <span>Stamping &amp; pushing slices to Orthanc…</span>
            <span>{progress.done} / {progress.total} ({pct}%)</span>
          </div>
          <div className="os-progress-track">
            <div className="os-progress-fill" style={{ width: `${pct}%` }} />
          </div>
        </div>
      )}

      <div className="os-actions">
        <button type="submit" className="primary with-icon" disabled={uploading || !patientId || !files.length}>
          <Icon name="upload" size={16} />
          {uploading ? "Uploading & Linking…" : "Upload to Orthanc & Link Patient"}
        </button>
      </div>

      <Msg m={msg} />

      {result && result.studies.length > 0 && (
        <div className="secret-box" role="status">
          <strong>
            Ready in Orthanc &amp; OncoSphere ({result.uploadedInstances} slice{result.uploadedInstances === 1 ? "" : "s"}
            {result.skippedFiles ? `, ${result.skippedFiles} non-DICOM skipped` : ""})
          </strong>
          <ul className="os-result-links">
            {result.studies.map((s) => (
              <li key={s.id}>
                <span>
                  <strong>{s.modality}</strong> {s.body_part ? `· ${s.body_part}` : ""} {s.description ? `— ${s.description}` : ""} ({s.study_date}, {s.series.length} series)
                </span>
                {canOpen && (
                  <>
                    {" · "}
                    <a href={`/dicom-viewer?study=${s.id}`} target="_blank" rel="noopener noreferrer">
                      Open in DICOM Viewer
                    </a>
                  </>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </form>
  );
}

function OrthancStudyRow({ row, patients, canOpen, onLinked, onAskDelete }) {
  const isLinked = row.status === "linked";
  const [reassigning, setReassigning] = useState(false);
  const [pickedPatient, setPickedPatient] = useState(() =>
    row.suggested_patient ? String(row.suggested_patient.id) : ""
  );
  const [bodyPart, setBodyPart] = useState(row.body_part || "");
  const [updateTags, setUpdateTags] = useState(false);
  const [busy, setBusy] = useState(false);
  const [rowErr, setRowErr] = useState("");

  useEffect(() => {
    if (!isLinked && row.suggested_patient && !pickedPatient) {
      setPickedPatient(String(row.suggested_patient.id));
    }
  }, [isLinked, row.suggested_patient, pickedPatient]);

  const submitLink = async ({ patientOverride, allowReassign = false, refreshOnly = false } = {}) => {
    const targetPatient = patientOverride || pickedPatient;
    if (!targetPatient) {
      setRowErr("Select a patient first.");
      return;
    }
    setBusy(true);
    setRowErr("");
    try {
      await api("/imaging/orthanc-studies/link/", {
        method: "POST",
        body: {
          orthanc_id: row.orthanc_id,
          patient: Number(targetPatient),
          body_part: refreshOnly ? "" : bodyPart.trim(),
          allow_reassign: allowReassign,
          update_orthanc_tags: refreshOnly ? false : updateTags,
        },
      });
      setReassigning(false);
      await onLinked();
    } catch (err) {
      setRowErr(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <tr>
      <td>
        <span className={`badge ${isLinked ? "os-badge-linked" : "os-badge-unlinked"}`}>
          {isLinked ? "Linked" : "Unlinked"}
        </span>
      </td>

      <td>
        <div className="os-study-meta">
          <div className="os-study-title">
            <span className="badge ordered">{row.modality}</span>
            <span>{row.description || "(No description)"}</span>
          </div>
          <small>
            {row.study_date || "No date"} · {row.series_count} series · {row.num_instances} slice{row.num_instances === 1 ? "" : "s"}
            {row.body_part ? ` · ${row.body_part}` : ""}
          </small>
          <span className="os-uid" title={row.study_uid}>
            UID: {row.study_uid}
          </span>
        </div>
      </td>

      <td>
        <div className="os-study-meta">
          <strong>{row.dicom_patient_id || "(empty PatientID)"}</strong>
          <small>{row.dicom_patient_name || "(no DICOM name)"}</small>
          {!isLinked && row.suggested_patient && (
            <span className="badge os-badge-match" style={{ alignSelf: "flex-start" }}>
              MRN matches {row.suggested_patient.name}
            </span>
          )}
        </div>
      </td>

      <td>
        {isLinked && !reassigning ? (
          <div className="os-study-meta">
            <strong>{row.linked_study.patient_name}</strong>
            <small>{row.linked_study.patient_mrn}</small>
            {row.linked_study.body_part && <small>Body part: {row.linked_study.body_part}</small>}
          </div>
        ) : (
          <div className="os-link-controls">
            <div className="os-link-row">
              <select
                value={pickedPatient}
                onChange={(e) => setPickedPatient(e.target.value)}
                disabled={busy}
                aria-label="Choose patient"
              >
                <option value="">Choose patient…</option>
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name || "(no name)"} · {p.mrn}
                  </option>
                ))}
              </select>
            </div>
            <label className="os-checkbox" title="Rewrites DICOM PatientID & PatientName in Orthanc while keeping UIDs">
              <input
                type="checkbox"
                checked={updateTags}
                onChange={(e) => setUpdateTags(e.target.checked)}
                disabled={busy}
              />
              Also update DICOM PatientID/Name inside Orthanc
            </label>
            {rowErr && <small style={{ color: "var(--danger)" }}>{rowErr}</small>}
          </div>
        )}
      </td>

      <td>
        {isLinked && !reassigning ? (
          <div className="os-actions">
            {canOpen && (
              <button
                type="button"
                className="sm primary"
                onClick={() => window.open(`/dicom-viewer?study=${row.linked_study.id}`, "_blank", "noopener")}
              >
                Open
              </button>
            )}
            <button
              type="button"
              className="sm"
              disabled={busy}
              title="Refresh series & slice counts from Orthanc"
              onClick={() => submitLink({ patientOverride: row.linked_study.patient_id, refreshOnly: true })}
            >
              {busy ? "Syncing…" : "Refresh"}
            </button>
            <button
              type="button"
              className="sm ghost"
              disabled={busy}
              onClick={() => {
                setPickedPatient(String(row.linked_study.patient_id));
                setBodyPart(row.linked_study.body_part || row.body_part || "");
                setReassigning(true);
                setRowErr("");
              }}
            >
              Reassign
            </button>
            <button
              type="button"
              className="sm danger"
              disabled={busy}
              onClick={() => onAskDelete(row)}
              title="Permanently delete from Orthanc and OncoSphere"
            >
              Delete
            </button>
          </div>
        ) : (
          <div className="os-actions">
            <button
              type="button"
              className="sm primary"
              disabled={busy || !pickedPatient}
              onClick={() => submitLink({ allowReassign: isLinked })}
            >
              {busy ? "Linking…" : isLinked ? "Save" : "Link Patient"}
            </button>
            {isLinked ? (
              <button type="button" className="sm ghost" disabled={busy} onClick={() => setReassigning(false)}>
                Cancel
              </button>
            ) : (
              <button
                type="button"
                className="sm danger"
                disabled={busy}
                onClick={() => onAskDelete(row)}
                title="Permanently delete from Orthanc"
              >
                Delete
              </button>
            )}
          </div>
        )}
      </td>
    </tr>
  );
}

function OrthancSync({ me }) {
  const canOpen = me.role !== "admin";
  const [patients] = useList("/patients/");
  const [appointments] = useList("/appointments/");

  const [inventory, setInventory] = useState({ studies: [], summary: { total: 0, unlinked: 0, linked: 0, auto_matchable: 0 } });
  const [loading, setLoading] = useState(true);
  const [offlineErr, setOfflineErr] = useState("");
  const [filter, setFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [autoSyncing, setAutoSyncing] = useState(false);
  const [banner, setBanner] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleting, setDeleting] = useState(false);

  const loadOrthanc = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api("/imaging/orthanc-studies/");
      setInventory(data);
      setOfflineErr("");
    } catch (err) {
      setOfflineErr(errorText(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadOrthanc();
  }, [loadOrthanc]);

  const handleAutoSync = async () => {
    if (autoSyncing) return;
    setAutoSyncing(true);
    setBanner(null);
    try {
      const res = await api("/imaging/orthanc-studies/auto-sync/", { method: "POST" });
      await loadOrthanc();
      if (res.synced_count > 0) {
        setBanner({
          ok: true,
          text: `Auto-synced ${res.synced_count} matching ${res.synced_count === 1 ? "study" : "studies"} by MRN.${res.skipped_conflicts ? ` (${res.skipped_conflicts} conflict skipped)` : ""}`,
        });
      } else {
        setBanner({ ok: true, text: "No new unlinked studies matched an existing patient MRN." });
      }
    } catch (err) {
      setBanner({ ok: false, text: errorText(err) });
    } finally {
      setAutoSyncing(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget || deleting) return;
    setDeleting(true);
    setBanner(null);
    try {
      await api(`/imaging/orthanc-studies/${deleteTarget.orthanc_id}/`, { method: "DELETE" });
      const label = deleteTarget.description || deleteTarget.modality || deleteTarget.study_uid;
      setDeleteTarget(null);
      await loadOrthanc();
      setBanner({ ok: true, text: `Deleted "${label}" from Orthanc and OncoSphere.` });
    } catch (err) {
      setDeleteTarget(null);
      setBanner({ ok: false, text: errorText(err) });
    } finally {
      setDeleting(false);
    }
  };

  const visibleStudies = useMemo(() => {
    const q = search.trim().toLowerCase();
    return inventory.studies.filter((row) => {
      if (filter === "unlinked" && row.status !== "unlinked") return false;
      if (filter === "linked" && row.status !== "linked") return false;
      if (!q) return true;
      const haystack = [
        row.study_uid,
        row.dicom_patient_id,
        row.dicom_patient_name,
        row.description,
        row.modality,
        row.body_part,
        row.linked_study?.patient_name,
        row.linked_study?.patient_mrn,
        row.suggested_patient?.name,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [inventory.studies, filter, search]);

  const { summary } = inventory;

  return (
    <>
      <div className="tiles">
        <div className="tile accent">
          <div className="label">Studies in Orthanc</div>
          <div className="value">{loading ? "…" : summary.total}</div>
        </div>
        <div className="tile">
          <div className="label">Unlinked (Needs Patient)</div>
          <div className="value">{loading ? "…" : summary.unlinked}</div>
        </div>
        <div className="tile">
          <div className="label">Linked to Patients</div>
          <div className="value">{loading ? "…" : summary.linked}</div>
        </div>
        <div className="tile">
          <div className="label">MRN Auto-Matches</div>
          <div className="value">{loading ? "…" : summary.auto_matchable}</div>
        </div>
      </div>

      <UploadToOrthanc
        patients={patients}
        appointments={appointments}
        canOpen={canOpen}
        onUploaded={loadOrthanc}
      />

      {offlineErr && (
        <div className="card os-offline" role="alert">
          <div className="os-head-row">
            <div>
              <h3>Orthanc server unreachable</h3>
              <p className="hint">
                {offlineErr} Make sure Orthanc is running (for example: <code>docker compose up -d orthanc</code>).
              </p>
            </div>
            <button type="button" className="with-icon" onClick={loadOrthanc} disabled={loading}>
              <Icon name="refreshCw" size={16} />
              Retry connection
            </button>
          </div>
        </div>
      )}

      <div className="card">
        <div className="os-head-row">
          <div>
            <h3>
              <Icon name="link" size={18} />
              Orthanc Study Inbox
            </h3>
            <p className="hint">
              Live list of studies currently inside Orthanc. Link any unlinked scan to a patient in one click, or reassign existing ones.
            </p>
          </div>
        </div>

        <div className="os-toolbar">
          <div className="segmented" role="tablist" aria-label="Filter Orthanc studies">
            <button type="button" className={filter === "all" ? "active" : ""} onClick={() => setFilter("all")}>
              All ({summary.total})
            </button>
            <button type="button" className={filter === "unlinked" ? "active" : ""} onClick={() => setFilter("unlinked")}>
              Unlinked
              {summary.unlinked > 0 && <span className="tab-count">{summary.unlinked}</span>}
            </button>
            <button type="button" className={filter === "linked" ? "active" : ""} onClick={() => setFilter("linked")}>
              Linked ({summary.linked})
            </button>
          </div>

          <div className="os-toolbar-right">
            <input
              type="search"
              className="os-search"
              placeholder="Search patient, MRN, UID, description…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
            <button
              type="button"
              className="with-icon"
              onClick={handleAutoSync}
              disabled={autoSyncing || loading || !!offlineErr}
              title="Automatically link all Orthanc studies whose DICOM PatientID matches a patient MRN"
            >
              <Icon name="checkCircle" size={16} />
              {autoSyncing
                ? "Auto-syncing…"
                : summary.auto_matchable > 0
                ? `Auto-sync MRNs (${summary.auto_matchable})`
                : "Auto-sync MRNs"}
            </button>
            <button
              type="button"
              className={`icon-btn${loading ? " spinning" : ""}`}
              onClick={loadOrthanc}
              disabled={loading}
              aria-label="Refresh Orthanc studies"
              title="Refresh from Orthanc"
            >
              <Icon name="refreshCw" size={18} />
            </button>
          </div>
        </div>

        <Msg m={banner} />

        <Table
          head={["Status", "Study in Orthanc", "DICOM Patient Tag", "OncoSphere Patient", "Actions"]}
          empty={loading ? "Loading studies from Orthanc…" : "No studies match this filter."}
          rows={visibleStudies.map((row) => (
            <OrthancStudyRow
              key={row.orthanc_id}
              row={row}
              patients={patients}
              canOpen={canOpen}
              onLinked={loadOrthanc}
              onAskDelete={setDeleteTarget}
            />
          ))}
        />
      </div>

      {deleteTarget && (
        <ConfirmDialog
          icon="trash"
          tone="danger"
          title="Delete study from Orthanc?"
          message={`This permanently removes "${deleteTarget.description || deleteTarget.modality}" (${deleteTarget.num_instances} slice${deleteTarget.num_instances === 1 ? "" : "s"}) from Orthanc${deleteTarget.linked_study ? ` and unlinks it from ${deleteTarget.linked_study.patient_name}` : ""}. This cannot be undone.`}
          confirmLabel={deleting ? "Deleting…" : "Delete permanently"}
          onConfirm={handleConfirmDelete}
          onCancel={() => !deleting && setDeleteTarget(null)}
        />
      )}
    </>
  );
}

export default {
  id: "orthanc-sync",
  label: "Orthanc Sync",
  description: "Upload DICOM scans straight to Orthanc with automatic patient MRN tagging, or link existing Orthanc studies.",
  order: 51,
  roles: ["clinical", "admin"],
  Component: OrthancSync,
};
