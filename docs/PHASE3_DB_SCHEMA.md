# OncoSphere — Database Schema Reference

> **Note:** The complete, up-to-date database schema and ER diagram covering all 10 Django apps (`accounts`, `patients`, `appointments`, `records`, `billing`, `imaging`, `cdss`, `integration`, `administration`, `reports`) now lives in [DATABASE_SCHEMA.md](./DATABASE_SCHEMA.md).

## Cross-Service Linking Keys
* **`patients_patient.mrn`** (unique string `MRN-...`) links Django patient records to Orthanc DICOM `PatientID` and HL7 `PID-3`.
* **`imaging_imagingstudy.orthanc_study_uid`** links DICOM studies in Orthanc to Django clinical records, Cornerstone3D `imaging_studyannotation` rows (including clinical notes, snapshots, and `records_medicalrecord` links), and `cdss_aireport` diagnostic drafts.
* **`billing_icd10code.code`** links standardized ICD-10 diagnoses across `records_recorddiagnosis`, `billing_service`, `billing_invoiceitem`, and `reports` analytics/exports.
