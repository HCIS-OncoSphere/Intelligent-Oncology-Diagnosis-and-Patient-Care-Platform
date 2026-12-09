# OncoSphere — Phase 2 & Phase 3 Database Schema

## 1. Cross-Service Linking Keys
* **`patients_patient.mrn`** (unique string) links Django patient records to Orthanc DICOM `PatientID` (`MRN-...`) and HL7 `PID-3`.
* **`imaging_imagingstudy.study_instance_uid`** & **`orthanc_study_id`** link DICOM studies in Orthanc to Django clinical records, Cornerstone3D annotations, and AI reports.

---

## 2. Core Phase 2 Tables
| Table | Key Columns | Purpose |
|---|---|---|
| `accounts_user` | `id`, `email` (unique), `role` (`DOCTOR`, `RADIOLOGIST`, `ADMIN`, `PATIENT`), `password` | Role-based authentication & audit attribution |
| `patients_patient` | `id`, `mrn` (unique), `first_name`, `last_name`, `date_of_birth`, `sex`, `user_id` (FK) | Master patient index & MRN anchor |
| `imaging_imagingstudy` | `id`, `patient_id` (FK), `study_instance_uid` (unique), `orthanc_study_id`, `modality`, `study_date`, `description` | Tracks imaging studies synced from Orthanc |
| `clinical_clinicalnote` | `id`, `patient_id` (FK), `author_id` (FK), `note_type`, `content`, `created_at` | Physician & radiology clinical documentation |
| `integration_hl7messagelog` | `id`, `message_type` (`ADT^A01`, `ORM^O01`, `ORU^R01`), `payload`, `status`, `created_at` | Audit trail for outbound HL7 MLLP messages |

---

## 3. Phase 3 Tables (Viewer Annotations & AI CDSS)

### `imaging_imagingannotation`
Stores 2D/3D measurements and ROI annotations drawn in the Cornerstone3D viewer.
* `id` (PK)
* `study_id` (FK -> `imaging_imagingstudy.id`, `ON DELETE CASCADE`)
* `author_id` (FK -> `accounts_user.id`)
* `series_instance_uid` (VARCHAR)
* `sop_instance_uid` (VARCHAR)
* `tool_type` (VARCHAR — e.g., `Length`, `Bidirectional`, `EllipticalROI`)
* `data_json` (JSONB — world coordinates, measurements, labels)
* `created_at` (TIMESTAMP)

### `cdss_aimodel`
Registry of deployed AI inference models and versions.
* `id` (PK)
* `name` (VARCHAR — e.g., `OncoSphere-LungCT-Detector`)
* `version` (VARCHAR)
* `modality` (VARCHAR — e.g., `CT`, `MR`)
* `is_active` (BOOLEAN)
* `created_at` (TIMESTAMP)

### `cdss_aireport`
Structured AI-generated diagnostic report linked to a patient and imaging study.
* `id` (PK)
* `patient_id` (FK -> `patients_patient.id`)
* `study_id` (FK -> `imaging_imagingstudy.id`)
* `model_id` (FK -> `cdss_aimodel.id`)
* `status` (VARCHAR — `DRAFT`, `ACCEPTED`, `EDITED`, `REJECTED`)
* `impression` (TEXT)
* `created_at` (TIMESTAMP)
* `updated_at` (TIMESTAMP)

### `cdss_aifinding`
Individual localized findings with 3D world-space bounding boxes and clinician-editable text.
* `id` (PK)
* `report_id` (FK -> `cdss_aireport.id`, `ON DELETE CASCADE`)
* `label` (VARCHAR)
* `confidence` (FLOAT)
* `world_bbox_json` (JSONB — `[x_min, y_min, z_min, x_max, y_max, z_max]` in DICOM patient coordinates)
* `summary` (TEXT)
* `edited_text` (TEXT, nullable — populated when clinician edits the finding)

### `cdss_aireportreview`
Human-in-the-loop sign-off record triggering outbound HL7 `ORU^R01` transmission.
* `id` (PK)
* `report_id` (FK -> `cdss_aireport.id`, `ON DELETE CASCADE`)
* `reviewer_id` (FK -> `accounts_user.id`)
* `action` (VARCHAR — `ACCEPT`, `EDIT`, `REJECT`)
* `notes` (TEXT)
* `reviewed_at` (TIMESTAMP)