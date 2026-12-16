# OncoSphere — System Architecture

OncoSphere is an oncology diagnosis, clinical care, DICOM imaging, AI decision-support (CDSS), billing, and HL7 v2 interoperability platform.

---

## 1. High-Level Architecture

```mermaid
flowchart LR
    Browser["React + Vite SPA\n(Cornerstone3D Viewer, Patient Portal, Clinician Chart)"]
    Django["Django REST Framework API\n(JWT Auth, RBAC, Clinical Modules, DICOMweb Proxy, CDSS)"]
    DB["PostgreSQL (Neon) / SQLite\n(EMR Tables & Audit Log)"]
    Orthanc["Orthanc PACS Server\n(Docker: DICOM Archive + DICOMweb)"]
    MONAI["MONAI CDSS Engine\n(SimpleITK + PyTorch/RetinaNet Lung Nodule Detector)"]
    HL7Srv["HL7 v2 MLLP Server\n(run_hl7_server / hl7_service/server.py)"]
    HL7Cli["External EMR / HL7 Client\n(hl7_service/client.py)"]

    Browser <-->|"HTTPS / JSON + JWT\n(/api/...)"| Django
    Browser <-->|"Authenticated DICOMweb\n(/api/imaging/dicom-web/...)"| Django
    Django <-->|"psycopg3 Pool"| DB
    Django <-->|"QIDO-RS / WADO-RS / REST\n(Server-to-Server Auth)"| Orthanc
    Django <-->|"Preprocess & Inference"| MONAI
    Django -->|"Outbound MLLP\n(ADT/SIU/ORM/ORU)"| HL7Srv
    HL7Cli <-->|"MLLP TCP (Port 2575)\nADT/SIU/ORM/ORU/QRY^A19"| HL7Srv
    HL7Cli <-->|"REST + JWT"| Django
```

---

## 2. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, Vite, React Router, Cornerstone3D (`@cornerstonejs/core`, `@cornerstonejs/tools`, `@cornerstonejs/dicom-image-loader`) |
| **Backend API** | Python 3.12, Django, Django REST Framework, `djangorestframework-simplejwt`, `drf-spectacular` (OpenAPI/Swagger), Argon2 password hashing |
| **Database** | PostgreSQL (Neon with `psycopg` 3 connection pooling; `USE_SQLITE=1` offline fallback) |
| **Medical Imaging (PACS)** | Orthanc (`jodogne/orthanc-plugins:1.12.10`) via Docker, proxied securely behind Django RBAC |
| **AI / CDSS** | `MONAI` (`lung_nodule_ct_detection` RetinaNet 3D), `PyTorch`, `SimpleITK`, `pydicom`, `numpy` |
| **Interoperability** | HL7 v2.5 over MLLP TCP (`hl7` library), `ADT`, `SIU`, `ORM`, `ORU`, `QRY^A19`/`ADR^A19`, `ACK`/`NACK`; ICD-10 standardized coding |
| **CI / DevOps** | GitHub Actions CI (`.github/workflows/ci.yml`), Docker Compose (`docker-compose.yml`), `scripts/backup.sh` |

---

## 3. Backend Modular Structure (`backend/`)

- **`accounts/`** — Custom `User` model (`admin`, `clinical`, `patient`), JWT login/refresh, Google OAuth, doctor self-registration & approval queue, notifications, password reset, shared RBAC permissions (`IsAdminRole`, `IsStaffRole`, `IsBillingStaff`, `IsBillingReader`, `IsPatientRole`).
- **`patients/`** — Patient demographics, unique `MRN-...` generation, oncology profile (`cancer_type`, `cancer_stage`), synthetic `seed` command.
- **`appointments/`** — `Doctor` profiles, weekly `DoctorAvailability`, conflict-checked 30-min slot booking, reschedule, cancel, and reminder queries.
- **`records/`** — `MedicalRecord`, `RecordDiagnosis` (ICD-10), `Prescription`, `TreatmentPlan`, `ClinicalOrder`, `OrderResult`, longitudinal chart endpoint (`/api/records/chart/`), and follow-up booking.
- **`billing/`** — `ICD10Code` catalog, `Service` price list, signal-driven visit auto-invoicing, `Invoice` / `InvoiceItem` (with ICD-10 fallback chain), and partial/full `Payment` (`cash`, `card`, `insurance`).
- **`imaging/`** — `ImagingStudy` & `ImagingSeries` registry, Orthanc sync & DICOM upload, authenticated DICOMweb proxy (`/api/imaging/dicom-web/`), Cornerstone3D `StudyAnnotation` persistence with clinical notes, PNG snapshots, and `MedicalRecord` linking.
- **`cdss/`** — `AIModel` registry, non-destructive CT preprocessing (`SimpleITK`), MONAI inference & pilot fallback, `AIReport` / `AIFinding` / `AIReportReview` human-in-the-loop workflow, slice PNG rendering, and patient-safe `/api/cdss/my-reports/`.
- **`integration/`** — Signal-driven outbound HL7 dispatch (`ADT^A04/A08`, `SIU^S12/S14/S15`, `ORM^O01`, `ORU^R01`), inbound HL7 processor (`QRY^A19` -> `ADR^A19`, `ORU^R01`, `ADT`/`SIU`/`ORM`), `Hl7Message` / `Hl7Ack` audit log, and `run_hl7_server` MLLP daemon.
- **`reports/`** — Clinic analytics (`/api/reports/summary/`) covering appointments, no-show rates, imaging modalities, AI acceptance rates, top ICD-10 diagnoses, revenue, and ICD-10 billing breakdown, plus CSV exports (`appointments`, `patients`, `diagnoses`, `invoices`).
- **`administration/`** — `AuditMiddleware` writing immutable `AuditLog` rows on state-changing requests, plus `SystemSetting` key-value configuration.

---

## 4. Security & Clinical Safety Boundaries

1. **Role-Based Access Control:** Every endpoint enforces JWT + role permissions; patients are strictly scoped to their own records, appointments, invoices, scans, and reviewed AI reports.
2. **Private Orthanc & Private Uploads:** Orthanc is never exposed directly to browsers—DICOMweb traffic passes through Django's `DicomWebProxyView`. Doctor license documents and annotated study snapshots use `PrivateStorage` outside `MEDIA_ROOT`.
3. **Human-in-the-Loop AI:** Every `AIReport` begins as `pending_review` and is invisible to patients until a clinician explicitly accepts or edits it.
4. **Resilient Integration & Billing Signals:** HL7 and auto-billing signals wrap non-critical side effects safely so external MLLP downtime never blocks clinical workflows.
