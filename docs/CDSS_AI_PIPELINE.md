# OncoSphere CDSS & AI Pipeline Documentation (Phase 3)

**Owner:** Aya Ahmed Farouk  
**Backend App:** `backend/cdss/`  
**Frontend Module:** `frontend/src/modules/cdss/`

---

## 1. Use Case, Dataset & Patient-Level Split

* **Clinical Task:** Automated pulmonary nodule detection on chest CT studies to assist oncology clinicians.
* **Model:** Pretrained MONAI bundle `lung_nodule_ct_detection` (`v0.6.9`, RetinaNet 3D detector).
* **Training Source & License:** Pretrained on **LUNA16** (derived from **LIDC-IDRI**); bundle license is **Apache-2.0**.
* **Local Pilot Dataset Split (Patient-Level):** 20 LIDC-IDRI patients split strictly by patient (no patient overlap across splits):
  * **Train:** 14 patients
  * **Validation:** 3 patients (`LIDC-IDRI-0033`, `LIDC-IDRI-0757`, `LIDC-IDRI-0143`)
  * **Held-Out Test:** 3 patients (`LIDC-IDRI-0229`, `LIDC-IDRI-0026`, `LIDC-IDRI-0090`)
* **Recorded Metrics (`v0.6.9`):**
  * `mAP_IoU_0.10_0.50_0.05_MaxDet_100`: `0.852`
  * `AP_IoU_0.10_MaxDet_100`: `0.858`
  * `mAR_IoU_0.10_0.50_0.05_MaxDet_100`: `0.998`
  * `AR_IoU_0.10_MaxDet_100`: `1.0`

---

## 2. Non-Destructive DICOM Preprocessing (`backend/cdss/preprocessing.py`)

Original DICOM files are **never modified**. All preprocessing writes to new intermediate arrays/files:

1. **`load_dicom_series(series_dir)`**: Reads sorted DICOM slices via `SimpleITK.ImageSeriesReader()` (automatically applying `RescaleSlope` and `RescaleIntercept` to convert to Hounsfield Units).
2. **`clip_hu(volume, lo=-1000, hi=400)`**: Clips CT HU values to the lung/soft-tissue window `[-1000, 400]`.
3. **`resample_volume(volume, spacing_xyz, new_spacing_xyz=(0.703125, 0.703125, 1.25))`**: Resamples 3D volumes to target millimeter spacing using linear interpolation.
4. **`prepare_nifti_from_dicom(...)`**: Exports the preprocessed volume as `.nii.gz` preserving physical spacing and origin.
5. **`prepare_mpr_volume(...)`**: Volume preprocessing helper supporting **Aliaa's** Phase 3 MPR (axial/sagittal/coronal) and 3D volume rendering.
6. **`world_boxes_to_findings(...)`**: Converts 3D world-space boxes `[cx, cy, cz, w, h, d]` (mm) to slice indices, `SOPInstanceUID`, `box_px`, `box_pct` (0–100% SVG overlay for `EmbeddedDicomViewer`), and `approx_diameter_mm`.

---

## 3. Clinician-in-the-Loop Workflow & Safety Rules

1. **Always `pending_review` initially:** Every report generated via `POST /api/cdss/reports/analyze/` starts with `status = "pending_review"` and carries the clinical disclaimer.
2. **Clinician sign-off (`POST /api/cdss/reports/{id}/review/`):** A clinician must explicitly `accept`, `edit` (custom summary and/or finding edits), or `reject` the report. Once reviewed, a second review attempt is rejected (`400`).
3. **Audit trail:** Every review records `reviewed_by`, `reviewed_at`, and an immutable `AIReportReview` entry.
4. **Role isolation:** Patients cannot access unreviewed AI reports via `/api/cdss/reports/` (`403`).

---

## 4. Live MONAI Inference vs. Team Fallback Mode

* **Live Mode:** When `CDSS_BUNDLE_DIR` (e.g. `D:/onco-ai/models/lung_nodule_ct_detection`), `CDSS_DICOM_ROOT` (`D:/onco-ai/data/raw/lidc_idri`), and `backend/requirements-ai.txt` (`monai`, `torch`, `SimpleITK`, `pydicom`, `nibabel`) are installed, `run_inference` runs the MONAI RetinaNet bundle directly on the DICOM series (and supports background execution via `async_run: true`).
* **Pilot Fallback Mode:** On teammate machines without the ~167 MB binary weights or PyTorch/MONAI installed, `run_inference` automatically uses the verified pilot output fixture (`backend/cdss/fixtures/sample_lidc_0229_findings.json`) filtered by the configured confidence threshold.
