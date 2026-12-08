# OncoSphere: Clinician guide

For doctors and other clinical staff. Your account is created by an administrator, or you register as a doctor and wait for approval (see 1).

## 1. Account and sign-in

- **Register as a doctor:** on the registration page choose the doctor option and fill in your specialty, **licence number** and optional details, and upload your licence document. Your account stays switched off until an administrator approves it. You are notified by email. If you try to sign in before then, the sign-in page tells you that the request is waiting or was rejected, and why.
- **Account made for you:** you receive a temporary password. At first sign-in you must replace it with your own.
- **Forgot password:** use the link on the sign-in page.

## 2. The menu

**Home**, **Patients**, **Appointments**, **Records**, **Invoices**, **Imaging**, **AI Reports**, **Reports** and **HL7 log**. Home shows today's patients and what is coming up.

## 3. Patients and the patient chart

**Patients** is the directory. Search by name or MRN and press **Open chart**. A chart has a summary (demographics, contact, emergency contact) and sections:

| Section | What it holds |
|---|---|
| **Records** | Visits, diagnoses, prescriptions, treatment plans, orders and results |
| **Appointments** | The patient's visits |
| **Imaging** | Their scans, with the viewer on the same page |
| **AI reports** | AI findings for their scans and their review status |
| **Invoices** | What was billed and what is paid |

## 4. Appointments

Open **Appointments**. **Today** and **Week** show your schedule, **All appointments** lists everything. After a visit you can mark it **Completed** or **No-show**, or **Reschedule** or **Cancel** it. Doctors do not book visits themselves; patients and the front desk do. The page also lists tomorrow's scheduled visits with phone numbers for reminder calls.

## 5. Records: visits, plans and orders

In **Records**, pick a patient and:

- **New visit:** enter notes, the **primary ICD-10 code**, optional linked appointment and follow-up recommendation, and add prescriptions (medication, dose, frequency, duration). Press **Save visit**. **Book follow-up** opens the booking for the same patient.
- **New treatment plan:** type, description, start and end date, then **Save plan**.
- **New order:** choose the order type (**Lab test**, **Imaging** or **Other**), describe it and press **Place order**. Enter the outcome later with **Save result**.
- **Print / save as PDF** produces the patient summary.

## 6. Invoices

Doctors can **read** invoices and the price list. Creating invoices, recording payments and changing prices is done by administrators, so if a charge is wrong, ask the front desk or an admin.

## 7. Imaging and the viewer

**Imaging** lists registered studies. Staff register a study that is already stored in the image server (Orthanc) by giving the patient, the study UID, the modality and the date, and can link it to an appointment of the **same** patient. Select a study to open it in the viewer (zoom, pan, window/level and the other tools described by the imaging team). Patients see their own scans in read-only mode only.

## 8. AI reports: review is mandatory

**AI Reports** supports lung nodule detection. **Every AI output is a draft. It never reaches the patient until a clinician accepts or edits it.** A banner on the page says so.

1. **Run AI inference on imaging study:** choose the study and start it. The new report appears in **Pending review**. While a job is still running it cannot be reviewed.
2. Open a report in **Pending review**. Check the **AI summary** and the **Detected findings**. Click a finding to jump to its slice; boxes on the slice show where the model looked. Use the slice slider and the CT window preset to inspect it yourself.
3. Decide in **Clinician Review**:
   - **Accept:** the findings are taken as correct.
   - **Edit:** change the summary and/or the wording of findings. You must change something.
   - **Reject:** the draft is wrong or unusable. It is never shown to the patient.
   Add a comment if useful. Accepting or editing can attach the report to one of **the same patient's** medical records.
4. A report can be decided **only once**. The decision, the reviewer and the time are logged and cannot be changed afterwards.

Use the filters **All / Pending review / Accepted / Edited / Rejected** to find reports. **Registered models** lists the model versions in use. Administrators register new ones.

**What the patient sees:** only reports you accepted or edited, as plain text: the summary, the findings (your edited wording where you changed it) and who reviewed them. They do not see confidence scores, model names, rejected findings or your review comments.

## 9. Reports, HL7 and good practice

- **Reports** shows clinic numbers: patients, appointments, no-show rate, imaging studies, AI reports and acceptance rate, and more.
- **HL7 log** lists messages sent to other hospital systems. **Resend** works for failed or queued messages.
- Check the patient name and MRN before you act on any chart or scan.
- Sign out when you leave a shared workstation.
