# OncoSphere — Clinical Staff User Guide

**Audience:** Oncologists and clinical staff (`clinical` role)  
**Platform:** OncoSphere — Intelligent Oncology Diagnosis & Patient Care Platform  
**Last updated:** Phase 4 (Final Release)

---

## 1. Getting Started & Signing In

1. Open the OncoSphere web application in your browser (desktop or mobile).
2. Click **Sign in** and enter your clinical account credentials (for demo environments, see `dr.salma` in [DEMO_SCENARIO.md](./DEMO_SCENARIO.md)).
   - If your account was created by an administrator with a temporary password, OncoSphere will prompt you to set a new password before accessing clinical pages.
   - If you registered via `/register/doctor`, wait for administrator approval before signing in.
3. After signing in, use the left sidebar (or top-left menu button on mobile) to navigate between modules:
   - **Home** (`/home`) — Quick overview and shortcuts.
   - **Patient Chart** (`/patients`) — Unified Patient Chart (records, appointments, imaging, AI reports, invoices).
   - **Appointments** (`/appointments`) — Daily agenda, week calendar, availability hours, and tomorrow's reminders.
   - **Records** (`/records`) — Medical records, ICD-10 diagnoses, prescriptions, treatment plans, and clinical orders.
   - **Imaging** (`/imaging`) — Full DICOM study list and interactive Cornerstone3D viewer.
   - **CDSS / AI Reports** (`/cdss`) — AI decision-support queue, CT slice preview with bounding-box overlay, and review sign-off.
   - **Reports** (`/reports`) — Clinic operational, imaging, AI acceptance, and revenue dashboards with CSV export.
4. Use the top bar to view **Notifications** (bell icon), switch **Light/Dark theme**, open **Your Profile** (`/profile`), or **Sign out**.

> **Role boundaries:** Clinical staff can manage their own schedule, document clinical records, order imaging, inspect DICOM studies, review AI reports, and view analytics. Reception/billing payments and system-wide user/audit administration are reserved for the `admin` role.

---

## 2. Managing Appointments & Calendar (`/appointments`)

When you open **Appointments**, your view defaults to your own schedule (`doctor` filter pre-selected to your account). Every view is stored in the URL so refreshing or using the browser Back button keeps your place.

### Views
| View | URL Query | Purpose |
| :--- | :--- | :--- |
| **Today** | `?view=today` | Chronological daily agenda for quick check-ins and visit actions. |
| **Week** | `?view=week` | 7-day calendar grid showing all visits across the week; switch weeks with previous/next controls and filter by doctor. |
| **All appointments** | `?view=list` | Searchable, filterable table of past and upcoming visits. |
| **My hours** | `?view=hours` | Configure your weekly recurring availability slots (day of week, start time, end time) used by the patient booking wizard. |
| **Tomorrow (N)** | `?view=reminders` | List of next-day scheduled visits for pre-visit preparation and reminders. |

### Visit Actions
- **Complete / No-show / Cancel:** Click the action on any scheduled visit. A confirmation dialog always appears first to prevent accidental status changes.
- **Move (Reschedule):** Click **Move** to pick a new available time slot for the patient.
- **Order imaging:** Directly from a visit card (in **Today**, **Week**, or **All appointments**), click **Order imaging** to open the imaging order dialog, add one or more scan rows (modality such as CT, MRI, PET, X-ray, Ultrasound, body part, and clinical indication), and submit them against the encounter.

---

## 3. Working in the Unified Patient Chart (`/patients`)

The **Patients** module is the primary clinician workspace tying together every part of a patient's oncology journey in one place.

1. Open **Patients** (`/patients`) and search by **name, MRN, or cancer type**.
2. Click a patient row to open their chart (`/patients/<id>`). The header displays demographics, MRN, cancer type/stage, and quick actions.
3. Switch between the five integrated tabs (URL-synced via `?tab=...`):

### Tab 1 — Records (`?tab=records`)
- Review longitudinal clinical notes, primary/secondary **ICD-10 diagnoses**, **prescriptions**, **treatment plans** (e.g., chemotherapy/radiotherapy cycles), and **clinical orders**.
- Add new clinical notes, diagnoses, prescriptions, or orders linked to the patient, and **Print** the patient record when needed.

### Tab 2 — Appointments (`?tab=appointments`)
- View the patient's upcoming and historical visits with status badges.
- Launch **Order imaging** directly against a specific visit so the order and resulting scan stay linked to the encounter.

### Tab 3 — Imaging (`?tab=imaging`)
- **Pending imaging orders:** Any `ordered` imaging requests appear at the top. Upload DICOM files via **Orthanc Sync** (`/orthanc-sync`) if needed, then click **Sync from Orthanc** on the order to link the study, mark the order fulfilled, and open it in the viewer.
- **Imaging studies & embedded DICOM viewer:** Studies display clear **Ready** / **Awaiting scan** status. Click any ready study row to load it into the interactive **Cornerstone3D DICOM viewer** right inside the chart:
  - Scroll through CT/MRI slices using the mouse wheel or slice slider.
  - Adjust **Window/Level**, **MPR (Axial/Coronal/Sagittal)**, **3D Volume Rendering**, and **Image Enhancement** filters (sharpening, smoothing, noise reduction).
  - Use **Zoom**, **Pan**, **Rotate**, **Compare Mode** (side-by-side studies), and measurement/annotation tools to inspect lesions.
  - Open **Notes & Record** in the viewer toolbar to save radiology clinical notes, capture an annotated slice snapshot, and attach them directly to a patient **Medical Record**.

### Tab 4 — AI Reports (`?tab=ai`)
> **Clinical Safety Rule:** AI outputs are decision-support drafts only. They **never** become part of the official medical record until a clinician reviews and explicitly accepts or edits them.

- **Run AI analysis:** Select one of the patient's imaging studies from the dropdown and click **Run AI analysis** to trigger the MONAI CDSS pipeline (lung nodule CT detection). The new report is created with status `Pending review`.
- **Inspect findings:** Click any report to open the detail panel showing:
  - Model version and confidence scores per finding.
  - Detected bounding boxes / overlays on the corresponding CT slices.
  - Structured findings summary.
- **Clinician review workflow:**
  - **Accept** — Confirm the AI findings as-is and attach/finalize the reviewed impression.
  - **Edit** — Modify the clinical summary or findings before approving.
  - **Reject** — Dismiss inaccurate or clinically irrelevant findings with a rationale.
- Accepted and edited AI reports can be **Printed / Saved as PDF** for clinical documentation. Every review decision is recorded in the system **Audit Log** and feeds the **AI acceptance rate** metric on the Reports dashboard.

### Tab 5 — Invoices (`?tab=invoices`)
- Read-only visibility into the patient's visit/procedure invoices and payment status (`pending`, `paid`, `cancelled`) so clinicians have context without handling financial transactions.

---

## 4. Using the Clinic Reports Dashboard (`/reports`)

Clinical staff and administrators can monitor clinic activity and AI performance at `/reports`:

1. **Select Period:** Choose `Last 7 days`, `Last 30 days`, `Last 90 days`, or `Last 365 days` (`?days=...`). Click the **Refresh** button to reload live counts.
2. **KPI Summary Tiles:**
   - **Patients** (total registered) and **Appointments** (completed/scheduled in selected period).
   - **Upcoming** scheduled visits and **No-show rate (%)**.
   - **Imaging studies** (total registered across modalities).
   - **AI reports** (total generated) and **AI acceptance rate (%)** — percentage of reviewed AI reports accepted by clinicians (`—` if none reviewed yet).
   - **Collected** and **Outstanding** revenue (when billing is active).
3. **Charts:**
   - *Imaging studies by modality* (CT, MRI, PET, X-ray, Ultrasound, Other).
   - *AI reports by review status* (Pending review, Accepted, Edited, Rejected).
   - *Appointments by status*, *Appointments per day*, and *Appointments by doctor*.
   - *Patients by gender*, *Patients by cancer type*, *Top diagnoses (ICD-10)*, and *Billing by ICD-10 (revenue)*.
   - *Invoices by status* and *Revenue by month*.
4. **CSV Export:** Click **Appointments CSV**, **Patients CSV**, **Diagnoses CSV**, or **Invoices CSV** to download a dated `.csv` file with standardized ICD-10 coding for offline reporting or clinical meetings.

---

## 5. Quick Troubleshooting

| Issue | What to check |
| :--- | :--- |
| **DICOM scan does not render in viewer** | Confirm Orthanc is running (`docker compose up`) and the study's `orthanc_id` is registered under the patient's Imaging tab. |
| **"Run AI analysis" fails or times out** | Verify the CDSS/MONAI inference service is active and the selected study is a valid CT series. |
| **AI acceptance rate shows `—`** | No AI reports have been reviewed yet (`accepted`, `edited`, or `rejected`). Review at least one pending report in **Patients → AI reports** or **CDSS**. |
| **Cannot mark an invoice as paid** | Payment collection is restricted to reception/administrators (`admin` role). Ask front-desk staff to process the payment. |
| **Sidebar covers screen on phone** | Tap the top-left menu icon or press `Esc` to close the mobile navigation drawer. |
