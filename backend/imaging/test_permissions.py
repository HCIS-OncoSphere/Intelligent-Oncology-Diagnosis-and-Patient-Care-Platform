"""Imaging permission checks added in the Phase 3 review.   python manage.py test imaging.test_permissions"""
from datetime import timedelta

from django.utils import timezone

from accounts.testing import BaseCase
from appointments.models import Appointment


class ImagingPermissionTests(BaseCase):
    def _appt(self, patient):
        t = timezone.now() + timedelta(days=2)
        return Appointment.objects.create(patient=patient, doctor=self.doctor, booked_by=self.dr, start_time=t, end_time=t + timedelta(minutes=30))

    def _body(self, uid, **extra):
        return dict(patient=self.pt1.id, orthanc_study_uid=uid, modality="CT", study_date="2026-11-10", **extra)

    def test_study_can_link_to_its_own_patients_appointment(self):
        self.as_doctor()
        r = self.c.post("/api/imaging/studies/", self._body("5.1", appointment=self._appt(self.pt1).id), format="json")
        self.assertEqual(r.status_code, 201)

    def test_study_cannot_link_to_another_patients_appointment(self):
        self.as_doctor()
        r = self.c.post("/api/imaging/studies/", self._body("5.2", appointment=self._appt(self.pt2).id), format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("appointment", r.data)

    def test_patch_cannot_swap_in_another_patients_appointment(self):
        self.as_doctor()
        sid = self.c.post("/api/imaging/studies/", self._body("5.3"), format="json").data["id"]
        r = self.c.patch(f"/api/imaging/studies/{sid}/", dict(appointment=self._appt(self.pt2).id), format="json")
        self.assertEqual(r.status_code, 400)

    def test_patient_cannot_open_or_configure_another_patients_study(self):
        self.as_doctor()
        sid = self.c.post("/api/imaging/studies/", self._body("5.4"), format="json").data["id"]
        self.as_p2()
        self.assertEqual(self.c.get(f"/api/imaging/studies/{sid}/").status_code, 404)
        self.assertEqual(self.c.get(f"/api/imaging/studies/{sid}/viewer-config/").status_code, 404)
        self.assertEqual(self.c.patch(f"/api/imaging/studies/{sid}/", dict(body_part="x"), format="json").status_code, 403)
        self.c.credentials()
        self.assertEqual(self.c.get(f"/api/imaging/studies/{sid}/viewer-config/").status_code, 401)
