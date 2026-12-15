from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from appointments.models import Doctor
from records.models import MedicalRecord
from accounts.testing import AccountsTestBase
from cdss.models import AIModel, AIReport
from cdss.preprocessing import world_boxes_to_findings


class CdssTests(AccountsTestBase):
    ADMIN_PW = "AdminPassword123!"
    DR_PW = "DoctorPassword123!"
    PT_PW = "PatientPassword123!"

    def setUp(self):
        super().setUp()
        doctor = Doctor.objects.create(user=self.clinical_user, specialty="Oncology", license_no="T01")
        self.record = MedicalRecord.objects.create(patient=self.patient_profile_1, doctor=doctor)
        self.login_user("dr_salma_test", self.DR_PW)
        self.study = self.client.post(
            "/api/imaging/studies/",
            {
                "patient": self.patient_profile_1.id,
                "orthanc_study_uid": "1.3.6.1.4.1.14519.5.2.1.6279.6001.118873832573622894386164980989",
                "modality": "CT",
                "body_part": "Chest",
                "description": "LIDC-IDRI-0229 Chest CT",
                "study_date": "2026-11-10",
            },
            format="json",
        ).data["id"]

        self.study_p2 = self.client.post(
            "/api/imaging/studies/",
            {
                "patient": self.patient_profile_2.id,
                "orthanc_study_uid": "1.2.840.10008.2",
                "modality": "CT",
                "body_part": "Lung",
                "study_date": "2026-11-12",
            },
            format="json",
        ).data["id"]

        self.login_user("admin_test", self.ADMIN_PW)
        self.model = self.client.post(
            "/api/cdss/models/",
            {
                "name": "lung_nodule_ct_detection",
                "version_tag": "v0.6.9",
                "framework": "MONAI",
                "dataset_name": "LUNA16 / LIDC-IDRI",
                "license": "Apache-2.0",
                "confidence_threshold": 0.5,
                "split_info": {"train": 14, "val": 3, "test": 3, "split_unit": "patient"},
                "metrics_json": {"mAP": 0.852, "AP": 0.858, "AR": 1.0},
            },
            format="json",
        ).data["id"]

    def test_only_admin_registers_models(self):
        self.login_user("dr_salma_test", self.DR_PW)
        r = self.client.post(
            "/api/cdss/models/",
            {"name": "x", "version_tag": "v9", "framework": "TF", "dataset_name": "d"},
            format="json",
        )
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.client.get("/api/cdss/models/").status_code, 200)
        self.assertEqual(self.client.get("/api/cdss/models/pipeline-status/").status_code, 200)

    def test_analyze_creates_pending_report_then_accept(self):
        self.login_user("dr_salma_test", self.DR_PW)
        with patch("cdss.inference._libs_ready", return_value=False):
            rep = self.client.post(
                "/api/cdss/reports/analyze/",
                {"study": self.study, "async_run": False},
                format="json",
            )
        self.assertEqual(rep.status_code, 201)
        self.assertEqual(rep.data["status"], "pending_review")
        self.assertEqual(rep.data["job_status"], "completed")
        self.assertEqual(rep.data["model_version"], "v0.6.9")
        self.assertTrue(rep.data["findings"])
        first_finding = rep.data["findings"][0]
        self.assertIn("box_px", first_finding["location_json"])
        self.assertIn("box_pct", first_finding["location_json"])

        done = self.client.post(
            f"/api/cdss/reports/{rep.data['id']}/review/",
            {"action": "accept", "comment": "Confirmed right upper lobe nodule."},
            format="json",
        )
        self.assertEqual(done.status_code, 200)
        self.assertEqual(done.data["status"], "accepted")
        self.assertEqual(done.data["record"], self.record.pk)
        self.assertEqual(done.data["findings"][0]["review_status"], "accepted")

        # Second review on already-reviewed report is blocked
        second = self.client.post(
            f"/api/cdss/reports/{rep.data['id']}/review/",
            {"action": "reject"},
            format="json",
        )
        self.assertEqual(second.status_code, 400)

    def test_edit_requires_changes_and_patients_have_no_access(self):
        self.login_user("dr_salma_test", self.DR_PW)
        with patch("cdss.inference._libs_ready", return_value=False):
            rep = self.client.post(
                "/api/cdss/reports/analyze/",
                {"study": self.study, "async_run": False},
                format="json",
            ).data

        # Edit with no summary/finding_edits returns 400
        self.assertEqual(
            self.client.post(
                f"/api/cdss/reports/{rep['id']}/review/",
                {"action": "edit"},
                format="json",
            ).status_code,
            400,
        )

        fid = rep["findings"][0]["id"]
        ok = self.client.post(
            f"/api/cdss/reports/{rep['id']}/review/",
            {
                "action": "edit",
                "summary": "Clinician adjusted primary nodule measurement.",
                "finding_edits": [{"finding": fid, "edited_text": "Benign granuloma 14mm"}],
            },
            format="json",
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data["status"], "edited")
        self.assertEqual(ok.data["findings"][0]["edited_text"], "Benign granuloma 14mm")

        # Patients cannot read unreviewed/internal AI reports endpoint
        self.login_user("patient_test", self.PT_PW)
        self.assertEqual(self.client.get("/api/cdss/reports/").status_code, 403)

    def test_patient_and_study_filtering_and_reports_summary(self):
        self.login_user("dr_salma_test", self.DR_PW)
        with patch("cdss.inference._libs_ready", return_value=False):
            r1 = self.client.post("/api/cdss/reports/analyze/", {"study": self.study, "threshold": 0.99, "async_run": False}, format="json").data
            wrong_study = self.client.post("/api/cdss/reports/analyze/", {"study": self.study_p2, "async_run": False}, format="json")
            self.assertEqual(wrong_study.status_code, 400)
            self.assertFalse(AIReport.objects.filter(study_id=self.study_p2).exists())
        r2 = self.client.post("/api/cdss/reports/", {"study": self.study_p2, "model": self.model}, format="json").data

        # Higher threshold keeps only >= 0.99 findings
        self.assertTrue(all(f["confidence"] >= 0.99 for f in r1["findings"]))

        # Patient filter used by Amira's Unified Patient Chart
        p1_reports = self.client.get(f"/api/cdss/reports/?patient={self.patient_profile_1.id}").data
        self.assertEqual(len(p1_reports), 1)
        self.assertEqual(p1_reports[0]["id"], r1["id"])

        # Accept one and reject one, then check Reports SummaryView metrics
        self.client.post(f"/api/cdss/reports/{r1['id']}/review/", {"action": "accept"}, format="json")
        self.client.post(f"/api/cdss/reports/{r2['id']}/review/", {"action": "reject"}, format="json")

        summary = self.client.get("/api/reports/summary/").data
        self.assertTrue(summary["modules"]["cdss"])
        self.assertEqual(summary["ai_reports_total"], 2)
        self.assertEqual(summary["ai_reports_reviewed"], 2)
        self.assertEqual(summary["ai_acceptance_rate"], 0.5)

    def test_analyze_without_model_fails(self):
        AIModel.objects.all().delete()
        self.login_user("dr_salma_test", self.DR_PW)
        r = self.client.post("/api/cdss/reports/analyze/", {"study": self.study, "async_run": False}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_world_boxes_to_findings_coordinate_conversion(self):
        headers = [
            SimpleNamespace(ImagePositionPatient=[0.0, 0.0, -100.0], InstanceNumber=1, SOPInstanceUID="1.2.3.1"),
            SimpleNamespace(ImagePositionPatient=[0.0, 0.0, -98.0], InstanceNumber=2, SOPInstanceUID="1.2.3.2"),
            SimpleNamespace(ImagePositionPatient=[0.0, 0.0, -96.0], InstanceNumber=3, SOPInstanceUID="1.2.3.3"),
        ]
        findings = world_boxes_to_findings(
            boxes_mm=[[10.0, 20.0, -98.1, 10.0, 10.0, 10.0], [0.0, 0.0, -96.0, 4.0, 4.0, 4.0]],
            scores=[0.95, 0.3],
            slice_headers=headers,
            orig_origin=(-100.0, -100.0, -100.0),
            orig_spacing=(0.5, 0.5, 2.0),
            threshold=0.5,
            image_shape_xy=(512, 512),
        )
        self.assertEqual(len(findings), 1)
        f = findings[0]
        self.assertEqual(f["slice_index"], 1)
        self.assertEqual(f["instance_number"], 2)
        self.assertEqual(f["sop_instance_uid"], "1.2.3.2")
        self.assertEqual(f["approx_diameter_mm"], 10.0)
        self.assertIn("box_px", f["location_json"])
        self.assertIn("box_pct", f["location_json"])

    def test_slice_image_endpoint_permissions_and_rendering(self):
        self.login_user("dr_salma_test", self.DR_PW)
        with patch("cdss.inference._libs_ready", return_value=False):
            rep = self.client.post("/api/cdss/reports/analyze/", {"study": self.study, "async_run": False}, format="json").data

        # When mocked rendering succeeds, returns PNG with slice headers
        fake_meta = {"slice_index": 102, "total_slices": 141, "instance_number": 39, "width": 512, "height": 512}
        with patch("cdss.views._verified_series_for_study", return_value="D:/fake/series"), \
             patch("cdss.views.render_dicom_slice_png", return_value=(b"\x89PNG\r\n\x1a\n", fake_meta)):
            res = self.client.get(f"/api/cdss/reports/{rep['id']}/slice-image/?slice=102&wl=-600&ww=1500")
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res["Content-Type"], "image/png")
            self.assertEqual(res["X-Slice-Index"], "102")
            self.assertEqual(res["X-Total-Slices"], "141")

        # Patients cannot fetch slice images via staff CDSS endpoint
        self.login_user("patient_test", self.PT_PW)
        self.assertEqual(
            self.client.get(f"/api/cdss/reports/{rep['id']}/slice-image/?slice=102").status_code,
            403,
        )

    def test_background_job_completes_before_linking(self):
        with patch("cdss.views.threading.Thread") as thread:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post("/api/cdss/reports/analyze/", {"study": self.study})
            self.assertEqual(response.status_code, 202)
            thread.return_value.start.assert_called_once()
            job = thread.call_args.kwargs
        report_id = response.data["id"]
        url = f"/api/cdss/reports/{report_id}/review/"
        self.assertEqual(self.client.post(url, {"action": "accept"}).status_code, 400)
        with patch("cdss.views.close_old_connections"), patch("cdss.inference._libs_ready", return_value=False):
            job["target"](*job["args"])
        rep = AIReport.objects.get(pk=report_id)
        self.assertEqual(rep.job_status, "completed")
        other = MedicalRecord.objects.create(patient=self.patient_profile_2, doctor=self.record.doctor)
        self.assertEqual(self.client.post(url, {"action": "accept", "record": other.pk}).status_code, 400)
        MedicalRecord.objects.create(patient=self.patient_profile_1, doctor=self.record.doctor)
        self.assertEqual(self.client.post(url, {"action": "accept"}).status_code, 400)
        accepted = self.client.post(url, {"action": "accept", "record": self.record.pk})
        self.assertEqual(accepted.data["record"], self.record.pk)
        chart = self.client.get(f"/api/records/{self.record.pk}/")
        self.assertEqual(chart.data["ai_reports"], [report_id])
        AIReport.objects.filter(pk=report_id).update(job_status=AIReport.JobStatus.FAILED)
        chart = self.client.get(f"/api/records/{self.record.pk}/")
        self.assertEqual(chart.data["ai_reports"], [])

    def test_live_input_and_preview_use_only_verified_study(self):
        from cdss.views import _study_inference, _verified_series_for_study
        from rest_framework.exceptions import ValidationError

        report = AIReport.objects.create(study_id=self.study, model_id=self.model)
        study = report.study
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            wrong = root / "LIDC-IDRI-0229"
            right = root / "verified"
            for folder in (wrong, right):
                folder.mkdir()
                (folder / "1.dcm").touch()
            (wrong / "2.dcm").touch()

            def read_header(path, **kwargs):
                uid = "1.2.3" if path.name == "2.dcm" else study.orthanc_study_uid
                return SimpleNamespace(StudyInstanceUID=uid, SeriesInstanceUID="1.2.3.4")

            reader = SimpleNamespace(dcmread=read_header, errors=SimpleNamespace(InvalidDicomError=ValueError))
            with patch("cdss.views.DEFAULT_DICOM_ROOT", root), patch.dict("sys.modules", pydicom=reader):
                with patch("cdss.views.run_inference", return_value={"mode": "monai_live"}) as run:
                    with self.assertRaises(ValidationError):
                        _study_inference(study, report.model, 0.5, str(wrong))
                    run.assert_not_called()
                    _study_inference(study, report.model, 0.5, None)
                    run.assert_called_once_with(study, report.model, threshold=0.5,
                                                dicom_dir=str(right.resolve()), allow_live=True)

                (right / "1.dcm").unlink()
                self.assertIsNone(_verified_series_for_study(study))
                with patch("cdss.views.run_inference", return_value={"mode": "monai_pilot_output", "summary": ""}) as run:
                    _study_inference(study, report.model, 0.5, None)
                    run.assert_called_once_with(study, report.model, threshold=0.5,
                                                dicom_dir=None, allow_live=False)
                with patch("cdss.views.render_dicom_slice_png") as render:
                    res = self.client.get(f"/api/cdss/reports/{report.pk}/slice-image/")
                    self.assertEqual(res.status_code, 404)
                    render.assert_not_called()

    def test_analyze_supports_all_three_pilot_studies_by_uid(self):
        self.login_user("dr_salma_test", self.DR_PW)
        cases = [
            ("1.3.6.1.4.1.14519.5.2.1.6279.6001.200080981983036698023153287807", "LIDC-IDRI-0033 Chest CT", 4),
            ("1.3.6.1.4.1.14519.5.2.1.6279.6001.823962363630113925122585468962", "LIDC-IDRI-0090 Chest CT", 1),
        ]
        for uid, desc, expected_count in cases:
            study_id = self.client.post(
                "/api/imaging/studies/",
                {
                    "patient": self.patient_profile_2.id,
                    "orthanc_study_uid": uid,
                    "modality": "CT",
                    "body_part": "Chest",
                    "description": desc,
                    "study_date": "2026-11-15",
                },
                format="json",
            ).data["id"]
            with patch("cdss.inference._libs_ready", return_value=False):
                rep = self.client.post(
                    "/api/cdss/reports/analyze/",
                    {"study": study_id, "async_run": False},
                    format="json",
                )
            self.assertEqual(rep.status_code, 201)
            self.assertEqual(len(rep.data["findings"]), expected_count)
            self.assertIn("Saved demo output.", rep.data["summary"])

    def test_slice_image_falls_back_to_orthanc_when_local_missing(self):
        import io
        import numpy as np
        import pydicom
        from pydicom.dataset import Dataset, FileDataset, FileMetaDataset
        from pydicom.uid import ExplicitVRLittleEndian

        self.login_user("dr_salma_test", self.DR_PW)
        with patch("cdss.inference._libs_ready", return_value=False):
            rep = self.client.post("/api/cdss/reports/analyze/", {"study": self.study, "async_run": False}, format="json").data

        # Build a minimal uncompressed 4x4 CT DICOM slice in memory
        meta = FileMetaDataset()
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
        meta.MediaStorageSOPInstanceUID = "1.2.3.99"
        ds = FileDataset("slice.dcm", {}, file_meta=meta, preamble=b"\0" * 128)
        ds.is_little_endian = True
        ds.is_implicit_VR = False
        ds.Rows = 4
        ds.Columns = 4
        ds.BitsAllocated = 16
        ds.BitsStored = 16
        ds.HighBit = 15
        ds.PixelRepresentation = 0
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.InstanceNumber = 30
        ds.SOPInstanceUID = "1.2.3.99"
        ds.RescaleSlope = 1
        ds.RescaleIntercept = -1024
        ds.PixelData = np.full((4, 4), 400, dtype=np.uint16).tobytes()
        dcm_buf = io.BytesIO()
        ds.save_as(dcm_buf)
        dcm_bytes = dcm_buf.getvalue()

        class FakeResp:
            def __init__(self, status_code=200, json_data=None, content=b""):
                self.status_code = status_code
                self._json = json_data
                self.content = content

            def json(self):
                return self._json

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

        class FakeSession:
            def __init__(self):
                self.auth = None

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, **kwargs):
                if url.endswith("/series"):
                    return FakeResp(200, [{"0020000E": {"Value": ["1.2.3.10"]}}])
                if url.endswith("/metadata"):
                    return FakeResp(200, [
                        {"00080018": {"Value": ["1.2.3.88"]}, "00200032": {"Value": [0, 0, -200.0]}, "00200013": {"Value": [50]}},
                        {"00080018": {"Value": ["1.2.3.99"]}, "00200032": {"Value": [0, 0, -100.0]}, "00200013": {"Value": [30]}},
                    ])
                if url.endswith("/instances/deadbeef-1234-5678-90ab-cdef12345678/file"):
                    return FakeResp(200, content=dcm_bytes)
                return FakeResp(404)

            def post(self, url, **kwargs):
                if url.endswith("/tools/lookup"):
                    return FakeResp(200, [{"Type": "Instance", "ID": "deadbeef-1234-5678-90ab-cdef12345678"}])
                return FakeResp(404)

        with patch("cdss.views._verified_series_for_study", return_value=None), \
             patch("requests.Session", return_value=FakeSession()):
            res = self.client.get(f"/api/cdss/reports/{rep['id']}/slice-image/?slice=1&wl=-600&ww=1500")

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Content-Type"], "image/png")
        self.assertEqual(res["X-CDSS-Dicom-Source"], "orthanc")
        self.assertEqual(res["X-Total-Slices"], "2")
        self.assertEqual(res["X-Slice-Index"], "1")
        self.assertEqual(res["X-Instance-Number"], "30")
