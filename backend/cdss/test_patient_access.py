
"""Patient-side access to AI reports (My imaging) and the permission fixes found in the Phase 3 review.

Run:  python manage.py test cdss.test_patient_access
"""
from django.utils import timezone

from accounts.testing import BaseCase
from cdss.models import AIFinding, AIModel, AIReport
from imaging.models import ImagingStudy
from records.models import MedicalRecord


class PatientReportAccessTests(BaseCase):
    def setUp(self):
        super().setUp()
        self.model = AIModel.objects.create(name="lung_nodule", version_tag="v1", framework="MONAI", dataset_name="LIDC")
        self.s1 = self._study(self.pt1, "1.1")
        self.s2 = self._study(self.pt2, "2.2")

    def _study(self, patient, uid):
        return ImagingStudy.objects.create(patient=patient, uploaded_by=self.dr, orthanc_study_uid=uid,
                                           modality="CT", body_part="Chest", study_date="2026-11-10")

    def _report(self, study, status, **kw):
        rep = AIReport.objects.create(study=study, model=self.model, status=status, summary="Draft summary",
                                      overall_confidence=0.91, reviewed_by=self.dr if status != "pending_review" else None,
                                      reviewed_at=timezone.now() if status != "pending_review" else None, **kw)
        AIFinding.objects.create(report=rep, label="Nodule, right upper lobe", confidence=0.91, slice_index=40, approx_diameter_mm=6.5)
        return rep

    # -- what a patient may see -------------------------------------------------------------------------------
    def test_patient_sees_only_own_accepted_or_edited_reports(self):
        mine_ok = self._report(self.s1, "accepted")
        mine_edit = self._report(self.s1, "edited")
        self._report(self.s1, "pending_review")
        self._report(self.s1, "rejected")
        self._report(self.s2, "accepted")  # somebody else's
        self.as_p1()
        r = self.c.get("/api/cdss/my-reports/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual({row["id"] for row in r.data}, {mine_ok.id, mine_edit.id})

    def test_failed_or_running_reports_are_hidden_even_if_status_is_accepted(self):
        rep = self._report(self.s1, "accepted")
        AIReport.objects.filter(pk=rep.pk).update(job_status="running")
        self.as_p1()
        self.assertEqual(self.c.get("/api/cdss/my-reports/").data, [])

    def test_other_patients_report_is_404_not_403(self):
        theirs = self._report(self.s2, "accepted")
        self.as_p1()
        self.assertEqual(self.c.get(f"/api/cdss/my-reports/{theirs.id}/").status_code, 404)

    def test_patient_payload_hides_internal_fields_and_uses_clinician_wording(self):
        rep = self._report(self.s1, "edited")
        f = rep.findings.first()
        f.edited_text = "Small nodule, follow-up CT in 3 months"
        f.review_status = "edited"
        f.save()
        gone = AIFinding.objects.create(report=rep, label="Rejected finding", confidence=0.5, review_status="rejected")
        self.as_p1()
        row = self.c.get(f"/api/cdss/my-reports/{rep.id}/").data
        for hidden in ("model", "model_name", "model_version", "overall_confidence", "confidence", "heatmap_path",
                       "error_message", "reviews", "record", "reviewed_by", "patient_mrn"):
            self.assertNotIn(hidden, row)
        self.assertEqual([x["text"] for x in row["findings"]], ["Small nodule, follow-up CT in 3 months"])
        self.assertNotIn("confidence", row["findings"][0])
        self.assertNotIn(gone.label, str(row))

    # -- who may call what ------------------------------------------------------------------------------------
    def test_my_reports_is_patient_only(self):
        self.assertEqual(self.c.get("/api/cdss/my-reports/").status_code, 401)
        self.as_doctor()
        self.assertEqual(self.c.get("/api/cdss/my-reports/").status_code, 403)
        self.as_admin()
        self.assertEqual(self.c.get("/api/cdss/my-reports/").status_code, 403)

    def test_patient_cannot_use_staff_report_endpoints(self):
        rep = self._report(self.s1, "pending_review")
        self.as_p1()
        self.assertEqual(self.c.get("/api/cdss/reports/").status_code, 403)
        self.assertEqual(self.c.get(f"/api/cdss/reports/{rep.id}/").status_code, 403)
        self.assertEqual(self.c.post(f"/api/cdss/reports/{rep.id}/review/", {"action": "accept"}, format="json").status_code, 403)
        self.assertEqual(self.c.post("/api/cdss/reports/analyze/", {"study": self.s1.id}, format="json").status_code, 403)
        self.assertEqual(self.c.get(f"/api/cdss/reports/{rep.id}/slice-image/").status_code, 403)
        self.assertEqual(self.c.get("/api/cdss/models/").status_code, 403)

    def test_my_reports_is_read_only(self):
        self.as_p1()
        self.assertEqual(self.c.post("/api/cdss/my-reports/", {}, format="json").status_code, 405)

    # -- fixes from the permission review ---------------------------------------------------------------------
    def test_report_cannot_be_attached_to_another_patients_record(self):
        other = MedicalRecord.objects.create(patient=self.pt2, doctor=self.doctor, notes="x")
        self.as_doctor()

        # "record" is read-only on create, so it is ignored.
        r = self.c.post(
            "/api/cdss/reports/",
            {"study": self.s1.id, "model": self.model.id, "record": other.id},
            format="json",
        )
        self.assertEqual(r.status_code, 201)
        self.assertIsNone(AIReport.objects.get(pk=r.data["id"]).record)

        # The same record must be rejected if supplied during clinician review.
        r = self.c.post(
            f"/api/cdss/reports/{r.data['id']}/review/",
            {"action": "accept", "record": other.id},
            format="json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("record", r.data)

    def test_analyze_refuses_a_folder_outside_the_dicom_root(self):
        self.as_doctor()
        r = self.c.post("/api/cdss/reports/analyze/", {"study": self.s1.id, "model": self.model.id, "dicom_dir": "/etc"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("dicom_dir", r.data)
        r = self.c.post("/api/cdss/reports/analyze/", {"study": self.s1.id, "model": self.model.id, "dicom_dir": "../../.."}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("dicom_dir", r.data)
