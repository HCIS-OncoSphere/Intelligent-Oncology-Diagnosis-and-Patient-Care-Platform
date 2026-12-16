# OncoSphere — Project Management & Team Collaboration

---

## 1. Methodology & Workflow

- **Iterative Phase-Based Agile Delivery:** Work was organized across four course phases (Phase 0 Setup → Phase 1 Design & ER Schema → Phase 2 Core Healthcare System → Phase 3 CDSS & DICOM Viewer → Phase 4 Final Integration, Bonus Features, Documentation & Demo).
- **Vertical Slice Ownership:** Each feature slice owns its Django app (`backend/<app>/`), tests (`tests.py`), React module (`frontend/src/modules/<module>/`), and Postman collection so teammates work independently without merge conflicts.
- **App Shell Discovery:** `frontend/src/App.jsx` automatically discovers `src/modules/*/index.jsx` modules by role and order, avoiding central routing conflicts.

---

## 2. Version Control & CI/CD

- **Repository & Branching:** Git / GitHub (`main` integration branch with feature branches such as `phase-4` merged after review).
- **Environment Hygiene:** Secrets (`DATABASE_URL`, `SECRET_KEY`, OAuth credentials) live in git-ignored `.env` files; `backend/.env.example` provides the template and `USE_SQLITE=1` enables offline testing.
- **Automated Continuous Integration (`.github/workflows/ci.yml`):** Every push and pull request runs:
  1. `python manage.py check`
  2. Full Django test suite across `accounts`, `patients`, `appointments`, `billing`, `records`, `imaging`, `integration`, `administration`, `cdss`, and `reports`
  3. Standalone HL7 MLLP test suite (`hl7_service/test_hl7.py`)
  4. Orthanc upload script tests (`scripts/test_orthanc_upload.py`)
  5. React/Vite production build (`npm ci && npm run build`)

---

## 3. Module & Team Ownership

| Area | Backend (`backend/`) | Frontend (`frontend/src/modules/`) |
|---|---|---|
| **Auth, RBAC, Admin & Audit** | `accounts/`, `administration/` | `shell/`, `admin/`, `profile/` |
| **Patients, Appointments & Reports** | `patients/`, `appointments/`, `reports/` | `patients/`, `appointments/`, `reports/`, `home/` |
| **Medical Records & Orders** | `records/` | `records/` |
| **Billing, Services & ICD-10** | `billing/` | `billing/` |
| **DICOM Imaging & Cornerstone3D Viewer** | `imaging/`, `orthanc/` | `imaging/`, `myimaging/`, `dicom-viewer/`, `orthanc-sync/`, `shared/EmbeddedDicomViewer.jsx` |
| **AI CDSS (MONAI Lung Nodule)** | `cdss/` | `cdss/`, `patients/AiReportsTab.jsx` |
| **HL7 v2 Protocol & Interoperability** | `integration/`, `hl7_service/` | `hl7/` |
