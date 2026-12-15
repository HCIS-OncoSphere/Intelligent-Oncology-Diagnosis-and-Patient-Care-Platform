"""Reports tests. The billing and records parts are checked only when those apps are installed."""
from datetime import timedelta

from django.apps import apps
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.testing import AccountsTestBase
from appointments.models import Appointment, Doctor


class ReportTests(AccountsTestBase):
    def setUp(self):
        super().setUp()
        self.doctor = Doctor.objects.create(user=self.clinical_user, specialty="Oncology", license_no="L1")
        now = timezone.now()
        for days, status in [(1, "scheduled"), (-1, "completed"), (-2, "no_show"), (-3, "cancelled")]:
            s = now + timedelta(days=days)
            Appointment.objects.create(patient=self.patient_profile_1, doctor=self.doctor, booked_by=self.clinical_user,
                                       start_time=s, end_time=s + timedelta(minutes=30), status=status, reason="x")

    def test_summary_numbers(self):
        self.login_user("admin_test", "AdminPassword123!")
        r = self.client.get("/api/reports/summary/")
        self.assertEqual(r.status_code, 200)
        d = r.data
        self.assertEqual(d["patients_total"], 2)
        self.assertEqual(d["patients_by_gender"], {"F": 1, "M": 1})
        self.assertEqual(d["appointments_total"], 3)  # the future one is in upcoming, not in the period
        self.assertEqual(d["appointments_by_status"], {"cancelled": 1, "completed": 1, "no_show": 1})
        self.assertEqual(d["upcoming_appointments"], 1)
        self.assertEqual(d["no_show_rate"], 0.5)
        self.assertEqual(d["appointments_by_doctor"][0]["count"], 2)  # cancelled ones are not counted
        self.assertEqual(sum(x["count"] for x in d["appointments_per_day"]), 3)

    def test_summary_period_parameter(self):
        self.login_user("dr_salma_test", "DoctorPassword123!")
        self.assertEqual(self.client.get("/api/reports/summary/?days=7").data["period_days"], 7)
        self.assertEqual(self.client.get("/api/reports/summary/?days=abc").status_code, 400)

    def test_summary_uses_few_queries(self):
        """Each query is a round trip to the database, so the dashboard keeps them to a handful."""
        self.login_user("admin_test", "AdminPassword123!")
        self.client.get("/api/reports/summary/")
        with CaptureQueriesContext(connection) as q:
            self.assertEqual(self.client.get("/api/reports/summary/").status_code, 200)
        extra = (
            3 * sum(apps.is_installed(a) for a in ("billing", "records"))
            + sum(apps.is_installed(a) for a in ("imaging", "cdss"))
        )
        self.assertLessEqual(len(q), 7 + extra, [x["sql"][:80] for x in q.captured_queries])

    def test_imaging_and_ai_summary_figures(self):
        from datetime import date
        from imaging.models import ImagingStudy

        ImagingStudy.objects.create(
            patient=self.patient_profile_1, uploaded_by=self.clinical_user,
            orthanc_study_uid="1.2.840.10008.1", modality="CT", body_part="Chest", study_date=date(2026, 4, 1),
        )
        ImagingStudy.objects.create(
            patient=self.patient_profile_1, uploaded_by=self.clinical_user,
            orthanc_study_uid="1.2.840.10008.2", modality="CT", body_part="Abdomen", study_date=date(2026, 4, 2),
        )
        ImagingStudy.objects.create(
            patient=self.patient_profile_2, uploaded_by=self.clinical_user,
            orthanc_study_uid="1.2.840.10008.3", modality="MR", body_part="Brain", study_date=date(2026, 4, 3),
        )
        self.login_user("admin_test", "AdminPassword123!")
        d = self.client.get("/api/reports/summary/").data
        self.assertTrue(d["modules"]["imaging"])
        self.assertEqual(d["imaging_studies_total"], 3)
        self.assertEqual(d["imaging_studies_by_modality"], {"CT": 2, "MR": 1})
        self.assertIn("ai_reports_total", d)
        self.assertIn("ai_reports_by_status", d)
        self.assertIn("ai_acceptance_rate", d)
        self.assertEqual(d["modules"]["cdss"], apps.is_installed("cdss"))

    def test_ai_report_counts_and_acceptance_rate(self):
        if not apps.is_installed("cdss"):
            self.skipTest("cdss app not installed")
        from datetime import date
        from cdss.models import AIModel, AIReport
        from imaging.models import ImagingStudy

        study = ImagingStudy.objects.create(
            patient=self.patient_profile_1, uploaded_by=self.clinical_user,
            orthanc_study_uid="1.2.840.10008.999", modality="CT", body_part="Chest", study_date=date(2026, 4, 4),
        )
        model = AIModel.objects.create(
            name="MONAI Lung Nodule", version_tag="test-v1.0", framework="MONAI", dataset_name="LIDC-IDRI",
        )
        for st in (AIReport.Status.PENDING, AIReport.Status.ACCEPTED, AIReport.Status.EDITED, AIReport.Status.REJECTED):
            AIReport.objects.create(study=study, model=model, status=st, overall_confidence=0.82)

        self.login_user("admin_test", "AdminPassword123!")
        d = self.client.get("/api/reports/summary/").data
        self.assertTrue(d["modules"]["cdss"])
        self.assertEqual(d["ai_reports_total"], 4)
        self.assertEqual(d["ai_reports_reviewed"], 3)
        self.assertEqual(d["ai_acceptance_rate"], round(2 / 3, 3))
        self.assertEqual(d["ai_reports_by_status"], {
            "accepted": 1, "edited": 1, "pending_review": 1, "rejected": 1,
        })

    def test_period_applies_to_every_appointment_number(self):
        old = timezone.now() - timedelta(days=60)
        Appointment.objects.create(patient=self.patient_profile_1, doctor=self.doctor, booked_by=self.clinical_user,
                                   start_time=old, end_time=old + timedelta(minutes=30), status="no_show")
        self.login_user("admin_test", "AdminPassword123!")
        d30 = self.client.get("/api/reports/summary/?days=30").data
        d90 = self.client.get("/api/reports/summary/?days=90").data
        self.assertEqual(d30["appointments_total"], 3)
        self.assertEqual(d90["appointments_total"], 4)
        self.assertEqual(d90["upcoming_appointments"], 1)
        self.assertEqual(d30["appointments_by_status"]["no_show"], 1)
        self.assertEqual(d90["appointments_by_status"]["no_show"], 2)
        self.assertEqual(d30["no_show_rate"], 0.5)
        self.assertEqual(d90["no_show_rate"], round(2 / 3, 3))
        self.assertEqual(d90["appointments_by_doctor"][0]["count"], 3)

    def test_patient_and_anonymous_blocked(self):
        self.assertEqual(self.client.get("/api/reports/summary/").status_code, 401)
        self.login_user("patient_test", "PatientPassword123!")
        self.assertEqual(self.client.get("/api/reports/summary/").status_code, 403)
        self.assertEqual(self.client.get("/api/reports/export/?type=patients").status_code, 403)

    def test_csv_exports(self):
        self.login_user("dr_salma_test", "DoctorPassword123!")
        pts = self.client.get("/api/reports/export/?type=patients")
        self.assertEqual(pts.status_code, 200)
        self.assertTrue(pts["Content-Type"].startswith("text/csv"))
        text = pts.content.decode("utf-8-sig")
        self.assertTrue(text.startswith("mrn,gender"))
        self.assertIn(self.patient_profile_1.mrn, text)
        appts = self.client.get("/api/reports/export/?type=appointments").content.decode("utf-8-sig")
        self.assertEqual(len(appts.strip().splitlines()), 5)  # header + 4 rows
        self.assertEqual(self.client.get("/api/reports/export/?type=foo").status_code, 400)
        inv = self.client.get("/api/reports/export/?type=invoices")
        self.assertEqual(inv.status_code, 200 if apps.is_installed("billing") else 400)

    def test_icd10_in_billing_summary_and_csv_exports(self):
        from billing.models import ICD10Code, Invoice, InvoiceItem, Service
        from records.models import MedicalRecord, RecordDiagnosis

        c25, _ = ICD10Code.objects.get_or_create(code="C25.9", defaults={"description": "Pancreas"})
        svc = Service.objects.create(name="Consult", price="500.00", icd10_code=c25)
        inv = Invoice.objects.create(patient=self.patient_profile_1, total_amount="500.00", due_date=timezone.now().date())
        InvoiceItem.objects.create(invoice=inv, service=svc, icd10_code=c25, quantity=1, unit_price="500.00", line_total="500.00")
        rec = MedicalRecord.objects.create(patient=self.patient_profile_1, doctor=self.doctor, notes="Visit")
        RecordDiagnosis.objects.create(record=rec, icd10_code=c25, is_primary=True)

        self.login_user("admin_test", "AdminPassword123!")
        summary = self.client.get("/api/reports/summary/").data
        self.assertEqual(summary["billing_by_icd10"][0]["code"], "C25.9")
        self.assertEqual(float(summary["billing_by_icd10"][0]["total_billed"]), 500.0)

        inv_csv = self.client.get("/api/reports/export/?type=invoices").content.decode("utf-8-sig")
        self.assertIn("icd10_codes", inv_csv.splitlines()[0])
        self.assertIn("C25.9", inv_csv)

        dx_csv = self.client.get("/api/reports/export/?type=diagnoses")
        self.assertEqual(dx_csv.status_code, 200)
        dx_text = dx_csv.content.decode("utf-8-sig")
        self.assertIn("icd10_code,icd10_description,is_primary", dx_text.splitlines()[0])
        self.assertIn("C25.9", dx_text)
