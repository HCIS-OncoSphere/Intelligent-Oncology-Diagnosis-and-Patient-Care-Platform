# OncoSphere — Live Demo Scenario Script

**Duration:** ~8–10 minutes (live end-to-end walkthrough)  
**Purpose:** Repeatable presentation script demonstrating every core clinical, imaging, AI/CDSS, billing, reporting, and interoperability capability of OncoSphere.

---

## 1. Pre-Demo Setup Checklist (10 Minutes Before Presenting)

Run these steps before stepping up to present so the demo is 100% repeatable:

1. **Start infrastructure & services:**
   ```bash
   docker compose up -d
   ```
   Verify **Orthanc PACS**, **Backend (Django REST)**, and **Frontend (Vite)** are reachable.
2. **Ensure demo data & AI model are seeded (idempotent):**
   ```bash
   cd backend
   python manage.py migrate
   python manage.py seed
   python manage.py seed_cdss
   ```
   *(If optional extended seed commands are prepared, run `seed_appointments` / `seed_records` and confirm 2–3 public LIDC-IDRI/CT sample studies are uploaded to Orthanc.)*
3. **Open three browser profiles (or two windows + incognito)** so you don't waste time logging in/out repeatedly:
   - Window A: **Patient** (`patient1`)
   - Window B: **Clinical Staff / Oncologist** (`dr.salma`)
   - Window C: **Administrator** (`admin`)

### Demo Accounts

| Role | Username | Password | Display Name / Context |
| :--- | :--- | :--- | :--- |
| **Patient** | `patient1` | `Patient12345` | Omar Hassan (Pancreatic, Stage II) |
| **Clinical Staff** | `dr.salma` | `Doctor12345` | Dr. Salma Nabil (Oncology, `EG-ONC-001`) |
| **Administrator** | `admin` | `Admin12345` | System Administrator (Reception, Billing, Audit) |

---

## 2. Live Walkthrough Script

### Act 1 — Patient Self-Service Booking & Portal (~1.5 min)
**Suggested speaker:** Alaa / Amira  
**Account:** `patient1` (Window A)

1. **Landing & Login:** Show the OncoSphere home page (`/`) and sign in as `patient1`.
2. **Book a Visit:** Go to **Appointments → Book a visit** (`/appointments?view=book`).
   - Select visit reason (e.g., **Follow-up visit** or **Imaging / scan** — highlight that the estimated service price appears automatically from the Billing catalog).
   - Pick **Dr. Salma Nabil** and choose the next available slot from her configured hours.
   - Confirm the booking.
3. **Show Patient View:** Briefly point out **My appointments**, **Invoices** (auto-generated pending invoice for the visit), and read-only patient imaging / reviewed AI results.

> **Talking point:** *"Booking a visit automatically checks the oncologist's live availability and generates the corresponding billing invoice — no duplicate entry."*

---

### Act 2 — Clinician Calendar & Unified Patient Chart (~2 min)
**Suggested speaker:** Amira  
**Account:** `dr.salma` (Window B)

1. **Day & Week Calendar:** Open **Appointments** (`/appointments?view=today` then switch to `?view=week`).
   - Show the newly booked appointment for **Omar Hassan** appearing on Dr. Salma's schedule.
   - Mention **My hours** (`?view=hours`) and **Tomorrow's reminders** (`?view=reminders`).
2. **Order Imaging from the Visit:** Click **Order imaging** on Omar's appointment.
   - Fill in modality (`CT`), body part (`Chest` or `Abdomen`), and clinical indication (e.g., *"Evaluate pulmonary nodules / staging follow-up"*), then submit.
3. **Open the Unified Patient Chart:** Navigate to **Patient Chart** (`/patients`), search for **Omar Hassan**, and open his chart (`/patients/<id>`).
   - Show the 5 integrated tabs in one workspace:
     - **Records:** Existing consultation note, primary ICD-10 diagnosis (`C25.9`), prescription (`Ondansetron 8 mg`), chemotherapy treatment plan (`FOLFIRINOX x6 cycles`), and record printing.
     - **Appointments:** Linked visits with status actions.
     - **Imaging:** Show the newly created **Pending imaging order** at the top (with **Sync from Orthanc** to fulfill it once scanned), and existing **Ready** CT studies below.

> **Talking point:** *"Instead of jumping across disconnected hospital screens, the oncologist sees records, visits, scans, AI findings, and invoice status on one unified patient chart."*

---

### Act 3 — Medical Imaging & Cornerstone3D DICOM Viewer (~1.5 min)
**Suggested speaker:** Aliaa  
**Account:** `dr.salma` (Window B)

1. **Inspect a CT Study:** In **Patients → Imaging** (or the full `/imaging` view), click a registered CT study to load it into the **Cornerstone3D DICOM viewer** (streamed securely through the authenticated Django proxy from Orthanc — never exposing Orthanc directly to the browser).
2. **Demonstrate Viewer Tools:**
   - Scroll through CT slices smoothly.
   - Adjust **Window/Level** presets (e.g., Lung vs. Soft Tissue).
   - Zoom/pan and demonstrate measurement/annotation persistence or side-by-side comparison mode (if enabled on the demo study).

> **Talking point:** *"DICOM pixels are proxied with JWT role-based access control, keeping Orthanc private while giving clinicians full interactive viewing in the browser."*

---

### Act 4 — AI Clinical Decision Support (MONAI CDSS) (~2 min)
**Suggested speaker:** Aya  
**Account:** `dr.salma` (Window B)

1. **Trigger AI Analysis:** Switch to the **AI reports** tab (`?tab=ai`) inside Omar's Patient Chart.
   - Point out the clinical safety banner: *"Clinician must review all AI outputs."*
   - Select the CT study and click **Run AI analysis** (or open a pre-generated `Pending review` report if running offline/fast).
2. **Inspect AI Findings & Overlay:** Open the report detail panel:
   - Highlight the registered model (`lung_nodule_ct_detection v0.6.9`, MONAI RetinaNet, evaluated on patient-level LUNA16/LIDC-IDRI split).
   - Show the detected nodule bounding box overlay on the CT slice along with confidence scores.
3. **Human-in-the-Loop Sign-Off:** Click **Accept** (or **Edit** to add a clinical note and approve).
   - Show the status updating from `Pending review` → `Accepted` (or `Edited`), and note that reviewed reports can be printed / saved as PDF.

> **Talking point:** *"AI never writes directly to the patient's chart; every output requires explicit clinician review and is logged for accountability."*

---

### Act 5 — Clinic Reports Dashboard & Billing Checkout (~1.5 min)
**Suggested speaker:** Amira / Aliaa  
**Account:** `dr.salma` (Window B) & `admin` (Window C)

1. **Reports Dashboard:** Open **Reports** (`/reports?days=30`).
   - Point out the updated KPI tiles: **Patients**, **Appointments**, **No-show rate**, **Imaging studies**, **AI reports**, and the live **AI acceptance rate** reflecting the review just completed.
   - Show the charts: *Imaging studies by modality*, *AI reports by review status*, *Appointments per day*, *Top ICD-10 diagnoses*, and *Revenue by month*.
   - Click **Appointments CSV** (or **Patients CSV**) to demonstrate instant export.
2. **Billing & Payment:** Switch to **Admin** (Window C) or **Patient** (Window A) and show the invoice checkout/payment flow updating the invoice to `paid` and updating **Collected** vs. **Outstanding** revenue on the dashboard.

---

### Act 6 — Audit Trail, API Docs, HL7 & Operations (~1 min)
**Suggested speaker:** Arwa / Sarah  
**Account:** `admin` (Window C)

1. **Audit Log:** Open **Admin** (`/admin`) to show that the AI review, record updates, and imaging access were automatically logged with actor, timestamp, and action.
2. **OpenAPI / Swagger:** Briefly flash `/api/docs/` to show the documented REST API endpoints.
3. **Interoperability & Reliability:** Mention HL7 v2 order/result messaging (`hl7_service/`), PostgreSQL/Neon + Orthanc Docker setup (`docker-compose.yml`), automated GitHub Actions CI, and backup/restore scripts (`scripts/backup.sh`).

---

## 3. Live Demo Fallback Plan

| If this happens live... | Do this immediately |
| :--- | :--- |
| **Live AI inference is slow on laptop CPU** | Click an existing pre-seeded `Pending review` AI report in the **AI reports** tab to demonstrate the overlay and **Accept/Edit** sign-off without waiting. |
| **Orthanc container isn't running / network drops** | Use the local DICOM CT slice preview in **CDSS** (`/cdss`) and show pre-recorded screenshots/studies. |
| **Database connection lags** | Switch `.env` to `USE_SQLITE=1` (with `DATABASE_URL` unset) and re-run `python manage.py seed && python manage.py seed_cdss` for instant local response. |
