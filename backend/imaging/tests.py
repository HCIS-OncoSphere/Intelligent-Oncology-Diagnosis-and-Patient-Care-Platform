from unittest.mock import Mock, patch

from accounts.testing import BaseCase


class ImagingTests(BaseCase):
    def body(self, uid="1.2.840.1"):
        return dict(patient=self.pt1.id, orthanc_study_uid=uid, modality="CT", body_part="Abdomen",
                    study_date="2026-11-10",
                    series_in=[dict(orthanc_series_uid=uid + ".1", modality="CT", num_instances=120)])

    def test_staff_registers_study_patient_reads_own(self):
        self.as_doctor()
        r = self.c.post("/api/imaging/studies/", self.body(), format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.data["series"][0]["num_instances"], 120)
        self.as_p1()
        self.assertEqual(len(self.c.get("/api/imaging/studies/").data), 1)
        self.assertEqual(self.c.post("/api/imaging/studies/", self.body("9.9"), format="json").status_code, 403)
        self.as_p2()
        self.assertEqual(len(self.c.get("/api/imaging/studies/").data), 0)

    def test_duplicate_uid_rejected(self):
        self.as_doctor()
        self.c.post("/api/imaging/studies/", self.body(), format="json")
        self.assertEqual(self.c.post("/api/imaging/studies/", self.body(), format="json").status_code, 400)

    def test_viewer_config(self):
        self.as_doctor()
        sid = self.c.post("/api/imaging/studies/", self.body(), format="json").data["id"]
        self.as_p1()
        cfg = self.c.get(f"/api/imaging/studies/{sid}/viewer-config/").data
        self.assertTrue(cfg["read_only"])
        self.assertTrue(cfg["dicomweb_root"].endswith("/dicom-web"))

    def test_patch_study_with_series_in_does_not_crash(self):
        self.as_doctor()
        sid = self.c.post("/api/imaging/studies/", self.body(), format="json").data["id"]
        r = self.c.patch(f"/api/imaging/studies/{sid}/", dict(body_part="Chest", series_in=[]), format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["body_part"], "Chest")

    def test_study_shows_patient_name_and_mrn(self):
        self.as_doctor()
        r = self.c.post("/api/imaging/studies/", self.body(), format="json")
        self.assertEqual(r.data["patient_mrn"], self.pt1.mrn)
        self.assertTrue(r.data["patient_name"])
        row = self.c.get("/api/imaging/studies/").data[0]
        self.assertEqual(row["patient_mrn"], self.pt1.mrn)

    def test_study_links_to_same_patient_appointment_and_filters(self):
        from datetime import timedelta
        from django.utils import timezone
        from appointments.models import Appointment

        start = timezone.now() + timedelta(days=1)
        appt1 = Appointment.objects.create(
            patient=self.pt1, doctor=self.doctor, booked_by=self.dr,
            start_time=start, end_time=start + timedelta(minutes=30),
        )
        appt2 = Appointment.objects.create(
            patient=self.pt2, doctor=self.doctor, booked_by=self.dr,
            start_time=start + timedelta(hours=1), end_time=start + timedelta(hours=1, minutes=30),
        )
        self.as_doctor()
        # Reject mismatched patient/appointment
        bad = self.c.post("/api/imaging/studies/", {**self.body("1.2.840.99"), "appointment": appt2.id}, format="json")
        self.assertEqual(bad.status_code, 400)

        # Link to matching appointment and filter by ?appointment=
        ok = self.c.post("/api/imaging/studies/", {**self.body("1.2.840.100"), "appointment": appt1.id}, format="json")
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.data["appointment"], appt1.id)
        self.c.post("/api/imaging/studies/", self.body("1.2.840.101"), format="json")
        rows = self.c.get(f"/api/imaging/studies/?appointment={appt1.id}").data
        self.assertEqual([r["id"] for r in rows], [ok.data["id"]])
        self.assertEqual(self.c.get("/api/imaging/studies/?appointment=bad").status_code, 400)
        self.assertEqual(self.c.get("/api/imaging/studies/?patient=bad").status_code, 400)

    @patch("imaging.views.requests.request")
    def test_proxy_checks_access_before_opening_orthanc(self, forward):
        url = "/api/imaging/dicom-web/studies/1.2.840.1/metadata"
        self.assertEqual(self.c.get(url).status_code, 401)
        self.as_doctor()
        self.c.post("/api/imaging/studies/", self.body(), format="json")
        self.as_p2()
        self.assertEqual(self.c.get(url).status_code, 404)
        self.as_p1()
        self.assertEqual(self.c.get("/api/imaging/dicom-web/studies").status_code, 403)
        self.assertEqual(self.c.get("/api/imaging/dicom-web/studies/9.9").status_code, 404)
        forward.assert_not_called()
        upstream = forward.return_value
        upstream.status_code = 200
        upstream.headers = {"Content-Type": "application/dicom+json"}
        upstream.iter_content.return_value = iter([b"[", b"]"])
        response = self.c.get(url, HTTP_ACCEPT="application/dicom+json")
        self.assertTrue(forward.call_args.kwargs["stream"])
        self.assertEqual(response["Content-Type"], "application/dicom+json")
        self.assertTrue(response.streaming)
        self.assertEqual(b"".join(response.streaming_content), b"[]")
        upstream.close.assert_called_once()

    @patch("imaging.sync.requests.Session")
    def test_staff_sync_by_exact_mrn_is_repeatable(self, session):
        api = session.return_value.__enter__.return_value
        api.post.return_value.json.return_value = [{
            "ID": "abc", "PatientMainDicomTags": {"PatientID": self.pt1.mrn},
            "MainDicomTags": {"StudyInstanceUID": "1.2.3", "StudyDate": "20261201"},
        }]
        api.get.return_value.json.return_value = [{
            "MainDicomTags": {"SeriesInstanceUID": "1.2.3.4", "Modality": "CT"}, "Instances": ["a", "b"],
        }]
        url = "/api/imaging/studies/sync/"
        self.as_p1()
        self.assertEqual(self.c.post(url, {"mrn": self.pt1.mrn}).status_code, 403)
        session.assert_not_called()
        self.as_doctor()
        first = self.c.post(url, {"mrn": self.pt1.mrn})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data[0]["series"][0]["num_instances"], 2)
        self.assertEqual(api.post.call_args.kwargs["json"]["Query"], {"PatientID": self.pt1.mrn})
        second = self.c.post(url, {"mrn": self.pt1.mrn})
        self.assertEqual(first.data, second.data)
        self.assertEqual(self.c.post(url, {"mrn": self.pt2.mrn}).status_code, 404)
        api.post.return_value.json.return_value[0]["PatientMainDicomTags"]["PatientID"] = self.pt2.mrn
        self.assertEqual(self.c.post(url, {"mrn": self.pt2.mrn}).status_code, 409)

    def test_study_annotations_roundtrip_and_permissions(self):
        self.as_doctor()
        sid = self.c.post("/api/imaging/studies/", self.body(), format="json").data["id"]
        ann_url = f"/api/imaging/studies/{sid}/annotations/"
        sample = [{"annotationUID": "ann-1", "metadata": {"toolName": "Length"}, "data": {"length": 12.4}}]
        put_res = self.c.put(ann_url, {"series_uid": "1.2.840.1.1", "annotations": sample}, format="json")
        self.assertEqual(put_res.status_code, 200)
        self.assertEqual(len(put_res.data["annotations"]), 1)

        self.as_p1()
        get_res = self.c.get(f"{ann_url}?series_uid=1.2.840.1.1")
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.data["annotations"][0]["annotationUID"], "ann-1")
        self.assertEqual(self.c.put(ann_url, {"series_uid": "1.2.840.1.1", "annotations": []}, format="json").status_code, 403)

    @patch("imaging.sync.requests.Session")
    def test_sync_uses_slice_date_when_study_date_is_missing(self, session):
        api = session.return_value.__enter__.return_value
        api.post.return_value.json.return_value = [{
            "ID": "abc", "PatientMainDicomTags": {"PatientID": self.pt1.mrn},
            "MainDicomTags": {"StudyInstanceUID": "1.2.3"},
        }]
        series = Mock()
        instance = Mock()
        api.get.side_effect = [series, instance]
        series.json.return_value = [{
            "MainDicomTags": {"SeriesInstanceUID": "1.2.3.4", "Modality": "CT"},
            "Instances": ["abc-def"],
        }]
        instance.json.return_value = {"ContentDate": "20250921"}
        self.as_doctor()
        response = self.c.post("/api/imaging/studies/sync/", {"mrn": self.pt1.mrn}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["study_date"], "2025-09-21")
