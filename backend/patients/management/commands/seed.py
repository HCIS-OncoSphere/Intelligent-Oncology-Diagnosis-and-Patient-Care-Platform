"""Synthetic demo data:  python manage.py seed"""
from datetime import date, time
from django.core.management.base import BaseCommand

from accounts.models import User
from appointments.models import Doctor, DoctorAvailability
from billing.models import ICD10Code, Service
from patients.models import Patient


class Command(BaseCommand):
    def handle(self, *args, **opts):
        admin, _ = User.objects.get_or_create(username="admin", defaults=dict(role="admin", is_staff=True, is_superuser=True, email="admin@onco.test"))
        admin.set_password("Admin12345"); admin.save()

        du, _ = User.objects.get_or_create(username="dr.salma", defaults=dict(role="clinical", first_name="Salma", last_name="Nabil", email="salma@onco.test"))
        du.set_password("Doctor12345"); du.save()
        doc, _ = Doctor.objects.get_or_create(user=du, defaults=dict(specialty="Oncology", license_no="EG-ONC-001"))
        for d in range(0, 5):  # Mon-Fri 09:00-17:00
            DoctorAvailability.objects.get_or_create(doctor=doc, day_of_week=d, defaults=dict(start_time=time(9), end_time=time(17)))

        pu, _ = User.objects.get_or_create(username="patient1", defaults=dict(role="patient", first_name="Omar", last_name="Hassan", email="omar@onco.test"))
        pu.set_password("Patient12345"); pu.save()
        Patient.objects.get_or_create(user=pu, defaults=dict(date_of_birth=date(1985, 4, 2), gender="M", phone="01000000000", cancer_type="Pancreatic", cancer_stage="II"))

        for code, desc, cat in [
            ("C25.9", "Malignant neoplasm of pancreas, unspecified", "Neoplasms"),
            ("C34.90", "Malignant neoplasm of unspecified part of bronchus or lung", "Neoplasms"),
            ("C50.9", "Malignant neoplasm of breast, unspecified", "Neoplasms"),
            ("C18.9", "Malignant neoplasm of colon, unspecified", "Neoplasms"),
            ("C61", "Malignant neoplasm of prostate", "Neoplasms"),
            ("C85.90", "Non-Hodgkin lymphoma, unspecified", "Neoplasms"),
            ("C91.00", "Acute lymphoblastic leukemia not having achieved remission", "Neoplasms"),
            ("D05.90", "Unspecified type of carcinoma in situ of unspecified breast", "In situ neoplasms"),
            ("R91.1", "Solitary pulmonary nodule", "Findings"),
            ("Z08", "Encounter for follow-up examination after completed treatment for malignant neoplasm", "Follow-up"),
            ("Z12.31", "Encounter for screening mammogram for malignant neoplasm of breast", "Screening"),
            ("Z51.0", "Encounter for antineoplastic radiation therapy", "Encounters"),
            ("Z51.11", "Encounter for antineoplastic chemotherapy", "Encounters"),
            ("Z51.12", "Encounter for antineoplastic immunotherapy", "Encounters"),
        ]:
            ICD10Code.objects.get_or_create(code=code, defaults=dict(description=desc, category=cat))
        # the last value is the booking reason the service is charged for (see billing/signals.py)
        for name, price, code, reason in [
            ("Oncology consultation", "500.00", "C25.9", "Consultation"),
            ("Follow-up visit", "300.00", None, "Follow-up visit"),
            ("CT scan - abdomen", "1800.00", "C25.9", "Imaging / scan"),
            ("Chemotherapy session", "4200.00", "Z51.11", "Chemotherapy session"),
            ("Radiotherapy session", "2500.00", "Z51.0", "Radiotherapy session"),
            ("Lab results review", "250.00", None, "Lab results review"),
        ]:
            svc, _ = Service.objects.get_or_create(name=name, defaults=dict(price=price, icd10_code_id=code, visit_reason=reason))
            if not svc.visit_reason:  # databases seeded before visit_reason existed
                svc.visit_reason = reason
                svc.save(update_fields=["visit_reason"])
        self.stdout.write(self.style.SUCCESS("Seeded: admin / dr.salma / patient1"))

        # sample clinical data for patient1 (idempotent)
        from records.models import MedicalRecord, RecordDiagnosis, Prescription, TreatmentPlan
        pt = Patient.objects.get(user=pu)
        if not MedicalRecord.objects.filter(patient=pt).exists():
            rec = MedicalRecord.objects.create(patient=pt, doctor=doc, notes="Initial oncology consultation. CT abdomen requested.")
            RecordDiagnosis.objects.create(record=rec, icd10_code_id="C25.9", is_primary=True)
            Prescription.objects.create(record=rec, medication="Ondansetron", dosage="8 mg", frequency="twice daily", duration="7 days")
            TreatmentPlan.objects.create(patient=pt, doctor=doc, record=rec, type="chemotherapy", description="FOLFIRINOX x6 cycles", start_date=date(2026, 12, 1))
