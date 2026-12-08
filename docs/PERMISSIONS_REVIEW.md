# Permission review: imaging, AI reports and HL7 endpoints

Scope: every endpoint added in Phase 2 and 3 (`imaging`, `cdss`, `integration`). Method: read each view and serializer, then test as anonymous, patient (own and someone else's data), doctor and admin. The checks are automated in `backend/imaging/test_permissions.py` and `backend/cdss/test_patient_access.py`.

Roles: **anon** = not signed in, **P** = patient, **Dr** = clinical staff, **Ad** = admin. A patient only ever gets their own rows; another patient's object answers 404 (not 403) so its existence is not revealed.

## Endpoint matrix (after the fixes)

| Endpoint | anon | P | Dr | Ad |
|---|---|---|---|---|
| `GET /api/imaging/studies/`, `GET .../{id}/` | 401 | own only | all | all |
| `POST`, `PATCH /api/imaging/studies/...` | 401 | 403 | yes | yes |
| `GET /api/imaging/studies/{id}/viewer-config/` | 401 | own only, `read_only: true` | yes | yes |
| `GET /api/cdss/models/`, `.../{id}/`, `.../pipeline-status/` | 401 | 403 | yes | yes |
| `POST/PUT/PATCH/DELETE /api/cdss/models/...` | 401 | 403 | 403 | yes |
| `GET/POST /api/cdss/reports/`, `.../{id}/` | 401 | 403 | yes | yes |
| `POST /api/cdss/reports/analyze/`, `.../{id}/review/`, `GET .../{id}/slice-image/` | 401 | 403 | yes | yes |
| `GET /api/cdss/my-reports/`, `.../{id}/` (**new**) | 401 | own, accepted or edited only | 403 | 403 |
| `GET /api/hl7/messages/`, `POST .../{id}/resend/` | 401 | 403 | yes | yes |

## Problems found and fixed

| # | Problem | Risk | Fix |
|---|---|---|---|
| 1 | `POST /cdss/reports/analyze/` took a free-text `dicom_dir` that was read from the server's disk | Any clinician could make the server read DICOM files from any folder it can reach | The folder must now be inside the configured DICOM root (`400` otherwise, `..` is resolved first) |
| 2 | `POST /cdss/reports/` accepted a `record` of any patient | An AI report could be attached to someone else's medical record. (`review` already checked this; direct create did not) | Create now rejects a record that belongs to a different patient than the study |
| 3 | `POST/PATCH /imaging/studies/` accepted any `appointment` | A study could be linked to another patient's appointment | A study can only be linked to an appointment of its own patient |
| 4 | Patients had no safe way to read reports | Staff serializers include model names, confidence, review comments and the linked record | New patient-only `my-reports` endpoint with its own serializer. Only `accepted` and `edited` reports of finished jobs, rejected findings left out, no confidence, model, comments or record |
| 5 | The old **Imaging** page was open to patients and showed raw viewer configuration (server address, UIDs) | Information leak, confusing | Patients now use **My imaging**. The read-only viewer no longer prints the server address, UIDs or the config box |
| 6 | Image requests made outside `api()` (the Cornerstone loader) had no token renewal | The viewer breaks after the 1-hour token expires | `frontend/src/shared/authFetch.js` renews the token, once, before it expires and retries on a 401 (details below) |

## Open items for the team (not changed)

1. **Admins can accept, edit or reject AI reports** (`IsStaffRole` includes admin). Clinical sign-off by a non-clinician is questionable. If the team agrees, restrict `review` to the clinical role in `ReportViewSet.get_permissions`. Left as is because demos may rely on it.
2. **Image bytes bypass Django.** `viewer-config` points the browser straight at Orthanc, which is protected only by one shared password. Arwa's DICOMweb proxy (with its 401/403/404 tests) must replace this before real use, and then Orthanc should not be reachable from outside.
3. **Orthanc defaults.** `docker-compose.yml` publishes ports 8042 (web) and 4242 (DICOM) and `orthanc.json` uses the password `change-me`. Change it and do not expose the ports beyond the machine.
4. **Pilot fallback.** If a study has no local DICOM folder, `slice-image` serves a slice from the pilot dataset (LIDC-IDRI-0229) and `analyze` can return fixture findings. A clinician could see a scan or findings that do not belong to the patient. Fine for demos; remove or label it clearly for the final delivery.
5. **No care-team scoping.** Every clinician can open every patient's studies and reports. This matches the rest of the system (the patient list), so it is a design decision, not a bug. Mention it in the final report.
6. **`docker-compose.yml` builds `./cdss_service`**, which is not in the repository. `docker compose up` fails on it. Use `docker compose up -d orthanc` or add the folder.

## Token expiry for image requests

The access token lives one hour and the refresh token seven days, and refresh tokens rotate. `api()` already handles this for normal calls. Requests that do not use `api()` must use `authFetch.js`:

- `getAccessToken()`: returns a token valid now; renews first if it expires within 60 seconds. Many simultaneous slice requests share one renewal.
- `authFetch(url, init)`: `fetch` with the token; on a 401 it renews once and retries.
- `authHeaders()`: `{ Authorization }` for libraries that take a header callback. **For the Cornerstone3D loader, call it from `beforeSend`** so every slice request carries a fresh token.
- When the refresh token is gone or rejected: tokens are cleared, `oncosphere:session-expired` fires on `window`, and the call fails with `SessionExpiredError`. **My imaging** listens and shows "Sign in again".

Verified in a browser against the running backend: an expired token is renewed and the request succeeds; three parallel requests cause one refresh; a dead refresh token ends the session cleanly.
