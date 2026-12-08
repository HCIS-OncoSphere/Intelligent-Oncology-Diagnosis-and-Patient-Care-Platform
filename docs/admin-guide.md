# OncoSphere: Administrator guide

For clinic administrators. Administrators manage accounts, money and system settings. They do not make clinical decisions.

## 1. What an administrator can do

| Area | Where | What |
|---|---|---|
| Doctor requests | **Admin → Doctor requests** | Approve or reject doctors who registered themselves |
| Staff accounts | **Admin → Add staff** | Create doctor accounts directly |
| System settings | **Admin → System Settings** | Change configuration values |
| Audit log | **Admin → Audit Log** | See who called what, and when |
| Billing | **Invoices** | Create invoices, record payments, keep the price list |
| Bookings | **Appointments → Book a visit** | Book a visit for any patient |
| Patients and imaging | **Patients**, **Imaging** | Open charts, register imaging studies |
| AI models | **AI Reports → Register AI model version** | Register model versions |
| Monitoring | **Reports**, **HL7 log** | Clinic numbers, message log with resend |

Home shows how many doctor requests are waiting. Choose **Review doctor requests** to go straight there.

## 2. Approve or reject doctors

1. Open **Admin → Doctor requests**. Filter by **Waiting**, **Approved**, **Rejected** or **All**.
2. Open a request. Check the name, specialty, **licence number**, experience and the uploaded licence (**View licence**).
3. **Approve** activates the account and notifies the doctor. **Reject…** asks for a reason, which the doctor sees when they try to sign in.

## 3. Create accounts for staff

Open **Admin → Add staff** (the **Add a doctor** form). Enter first and last name, email, phone, specialty and licence number (experience, education, languages, focus areas and a licence file are optional). The account is active at once. The screen shows a **temporary password** one time: give it to the person safely. They must replace it at first sign-in.

Patients register themselves. If a patient cannot sign in, they use **Forgot password**. There is no button yet for switching an account off: use the API call `PATCH /api/users/<id>/` with `{"is_active": false}` (the **Deactivate user** request in the `1_Accounts_Patients` Postman collection). Admins cannot switch off their own account.

## 4. Invoices and the price list

- Booking a visit opens a **pending** invoice automatically. Patients can pay by card online, or you record **cash, card or insurance** with **Record payment** at the desk.
- **New invoice for something not booked as a visit:** choose the patient, service and quantity, then **Create invoice**. Only administrators can create invoices; doctors can only read them.
- The **Price list** tab holds services and prices. Changing a price affects new invoices only.
- Open any invoice for a printable receipt.

## 5. Imaging and AI administration

- **Register a study:** **Imaging → Register study** with patient, Orthanc study UID, modality, body part and date. The study must already exist in Orthanc. A study can only be linked to an appointment of the same patient.
- **Register a model version:** **AI Reports → Register AI model version** with name, version tag, framework, dataset, licence and the confidence threshold. Record the dataset licence and keep the version tag stable, since every report names the version that produced it.
- Reviewing AI reports is a **clinical** task. Ask a clinician to do it.

## 6. Settings and audit log

- **System Settings:** add, change or delete a configuration key. Deleting asks for confirmation.
- **Audit Log:** filter by method (create, replace, update, delete) to see what changed. Use it to answer "who did this?" and keep it for your records.

## 7. Operations checklist

| Task | How |
|---|---|
| Start demo data | `python manage.py seed` (creates admin, a doctor and a patient) |
| Run the checks | `python manage.py test` in `backend/` |
| Image server | `docker compose up -d orthanc`. Change the default Orthanc password in `orthanc/orthanc.json` and `docker-compose.yml` before any real use |
| Backups and security | See `docs/BACKUP_AND_SECURITY.md` |
| Email | Without `EMAIL_HOST` in `.env`, messages (approvals, temporary passwords) appear in the server console instead of being sent |

## 8. Good practice

- Change the demo passwords (`Admin12345` and the others) before anyone outside the team uses the system.
- Give each person their own account. Do not share logins.
- Do not expose the Orthanc ports (8042, 4242) to the internet. Patients and staff reach images only through the application.
- Review the audit log regularly.
