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
        self.assertEqual(self.c.head(url).status_code, 404)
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
        self.assertEqual(response["Cache-Control"], "private, no-store")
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
        instance.json.return_value = {"AcquisitionDate": "20250231", "ContentDate": "20250921"}
        self.as_doctor()
        response = self.c.post("/api/imaging/studies/sync/", {"mrn": self.pt1.mrn}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["study_date"], "2025-09-21")

    def _make_dcm_bytes(self, study_uid="1.2.840.777", series_uid="1.2.840.777.1", sop_uid="1.2.840.777.1.1", patient_id="ANON-001"):
        import io
        import pydicom
        from pydicom.dataset import FileDataset, FileMetaDataset
        from pydicom.uid import CTImageStorage, ExplicitVRLittleEndian

        meta = FileMetaDataset()
        meta.MediaStorageSOPClassUID = CTImageStorage
        meta.MediaStorageSOPInstanceUID = sop_uid
        meta.TransferSyntaxUID = ExplicitVRLittleEndian
        ds = FileDataset("slice.dcm", {}, file_meta=meta, preamble=b"\0" * 128)
        ds.PatientID = patient_id
        ds.PatientName = "Anonymous"
        ds.StudyInstanceUID = study_uid
        ds.SeriesInstanceUID = series_uid
        ds.SOPClassUID = CTImageStorage
        ds.SOPInstanceUID = sop_uid
        ds.Modality = "CT"
        ds.StudyDate = "20261205"
        ds.StudyDescription = "Chest CT"
        ds.Rows = 2
        ds.Columns = 2
        ds.BitsAllocated = 16
        ds.BitsStored = 16
        ds.HighBit = 15
        ds.PixelRepresentation = 1
        ds.SamplesPerPixel = 1
        ds.PhotometricInterpretation = "MONOCHROME2"
        ds.PixelData = b"\x00\x00" * 4
        buf = io.BytesIO()
        ds.save_as(buf)
        return buf.getvalue()

    @patch("imaging.sync.requests.Session")
    def test_orthanc_studies_inventory_and_permissions(self, session):
        # Unauthenticated -> 401; Patient -> 403
        self.assertEqual(self.c.get("/api/imaging/orthanc-studies/").status_code, 401)
        self.as_p1()
        self.assertEqual(self.c.get("/api/imaging/orthanc-studies/").status_code, 403)
        session.assert_not_called()

        # Pre-register one study as linked
        self.as_doctor()
        self.c.post("/api/imaging/studies/", self.body("1.2.840.1"), format="json")

        api = session.return_value.__enter__.return_value
        studies_resp = Mock()
        studies_resp.json.return_value = [
            {
                "ID": "aaa-111",
                "PatientMainDicomTags": {"PatientID": self.pt1.mrn, "PatientName": "Old^Name"},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.1", "StudyDate": "20261110", "StudyDescription": "Abdomen CT"},
                "Series": ["s1"],
            },
            {
                "ID": "bbb-222",
                "PatientMainDicomTags": {"PatientID": self.pt2.mrn, "PatientName": "LIDC^0033"},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.2", "StudyDate": "20261201", "StudyDescription": "Lung CT"},
                "Series": ["s2"],
            },
            {
                "ID": "ccc-333",
                "PatientMainDicomTags": {"PatientID": "LIDC-UNKNOWN", "PatientName": "Anon"},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.3", "StudyDate": "20261202", "StudyDescription": "Brain MRI"},
                "Series": ["s3"],
            },
        ]
        s1, s2, s3 = Mock(), Mock(), Mock()
        s1.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.1.1", "Modality": "CT"}, "Instances": ["i1", "i2"]}]
        s2.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.2.1", "Modality": "CT", "BodyPartExamined": "CHEST"}, "Instances": ["i3"]}]
        s3.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.3.1", "Modality": "MR"}, "Instances": ["i4", "i5", "i6"]}]
        api.get.side_effect = [studies_resp, s1, s2, s3]

        res = self.c.get("/api/imaging/orthanc-studies/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["summary"], {"total": 3, "unlinked": 2, "linked": 1, "auto_matchable": 1})
        by_id = {row["orthanc_id"]: row for row in res.data["studies"]}
        self.assertEqual(by_id["aaa-111"]["status"], "linked")
        self.assertEqual(by_id["aaa-111"]["linked_study"]["patient_mrn"], self.pt1.mrn)
        self.assertEqual(by_id["bbb-222"]["status"], "unlinked")
        self.assertEqual(by_id["bbb-222"]["suggested_patient"]["id"], self.pt2.id)
        self.assertEqual(by_id["ccc-333"]["status"], "unlinked")
        self.assertIsNone(by_id["ccc-333"]["suggested_patient"])

    @patch("imaging.sync.requests.Session")
    def test_orthanc_link_reassign_and_tag_update(self, session):
        api = session.return_value.__enter__.return_value
        study_resp = Mock()
        study_resp.json.return_value = {
            "ID": "bbb-222",
            "PatientMainDicomTags": {"PatientID": "ANON-001"},
            "MainDicomTags": {"StudyInstanceUID": "1.2.840.55", "StudyDate": "20261203", "StudyDescription": "Thorax"},
        }
        series_resp = Mock()
        series_resp.json.return_value = [{
            "MainDicomTags": {"SeriesInstanceUID": "1.2.840.55.1", "Modality": "CT", "BodyPartExamined": "CHEST"},
            "Instances": ["i1", "i2"],
        }]
        api.get.side_effect = [study_resp, series_resp]

        # Patient forbidden
        self.as_p1()
        self.assertEqual(self.c.post("/api/imaging/orthanc-studies/link/", {"orthanc_id": "bbb-222", "patient": self.pt1.id}, format="json").status_code, 403)

        # Doctor links unlinked study
        self.as_doctor()
        r = self.c.post(
            "/api/imaging/orthanc-studies/link/",
            {"orthanc_id": "bbb-222", "patient": self.pt1.id, "body_part": "Lung"},
            format="json",
        )
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["patient"], self.pt1.id)
        self.assertEqual(r.data["body_part"], "Lung")
        self.assertEqual(r.data["series"][0]["num_instances"], 2)

        # Linking to another patient without allow_reassign -> 409
        api.get.side_effect = [study_resp, series_resp]
        conflict = self.c.post(
            "/api/imaging/orthanc-studies/link/",
            {"orthanc_id": "bbb-222", "patient": self.pt2.id},
            format="json",
        )
        self.assertEqual(conflict.status_code, 409)

        # Reassign + update Orthanc tags -> 200 and calls /modify + DELETE old study
        mod_resp = Mock()
        mod_resp.json.return_value = {"ID": "bbb-222-eee"}
        api.post.return_value = mod_resp
        del_resp = Mock(status_code=200)
        api.delete.return_value = del_resp
        new_study_resp = Mock()
        new_study_resp.json.return_value = {
            "ID": "bbb-222-eee",
            "PatientMainDicomTags": {"PatientID": self.pt2.mrn},
            "MainDicomTags": {"StudyInstanceUID": "1.2.840.55", "StudyDate": "20261203", "StudyDescription": "Thorax"},
        }
        api.get.side_effect = [new_study_resp, series_resp]
        reassigned = self.c.post(
            "/api/imaging/orthanc-studies/link/",
            {"orthanc_id": "bbb-222", "patient": self.pt2.id, "allow_reassign": True, "update_orthanc_tags": True},
            format="json",
        )
        self.assertEqual(reassigned.status_code, 200)
        self.assertEqual(reassigned.data["patient"], self.pt2.id)
        self.assertEqual(api.post.call_args.kwargs["json"]["Replace"]["PatientID"], self.pt2.mrn)
        api.delete.assert_called_once()

    @patch("imaging.sync.requests.Session")
    def test_orthanc_upload_stamps_mrn_pushes_to_orthanc_and_links_patient(self, session):
        import io
        import zipfile
        import pydicom
        from django.core.files.uploadedfile import SimpleUploadedFile

        api = session.return_value.__enter__.return_value
        uploaded_blobs = []

        def fake_post(url, data=None, **kwargs):
            uploaded_blobs.append((url, data))
            resp = Mock(ok=True, status_code=200)
            resp.json.return_value = {"ID": f"a000-{len(uploaded_blobs)}", "ParentStudy": "deadbeef-0001", "Status": "Success"}
            return resp

        api.post.side_effect = fake_post
        study_resp = Mock()
        study_resp.json.return_value = {
            "ID": "deadbeef-0001",
            "PatientMainDicomTags": {"PatientID": self.pt1.mrn},
            "MainDicomTags": {"StudyInstanceUID": "1.2.840.777", "StudyDate": "20261205", "StudyDescription": "Chest CT"},
        }
        series_resp = Mock()
        series_resp.json.return_value = [{
            "MainDicomTags": {"SeriesInstanceUID": "1.2.840.777.1", "Modality": "CT"},
            "Instances": ["a000-1", "a000-2"],
        }]
        api.get.side_effect = [study_resp, series_resp]

        dcm1 = self._make_dcm_bytes(sop_uid="1.2.840.777.1.1")
        dcm2 = self._make_dcm_bytes(sop_uid="1.2.840.777.1.2")

        # Pack dcm2 + a non-DICOM readme into a zip archive to test both direct .dcm and .zip uploads
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w") as zf:
            zf.writestr("series/slice_002.dcm", dcm2)
            zf.writestr("series/README.txt", b"not a dicom file")

        f1 = SimpleUploadedFile("slice_001.dcm", dcm1, content_type="application/dicom")
        f2 = SimpleUploadedFile("extra.zip", zbuf.getvalue(), content_type="application/zip")

        # Patient forbidden
        self.as_p1()
        self.assertEqual(
            self.c.post("/api/imaging/orthanc-studies/upload/", {"patient": self.pt1.id, "files": [f1]}, format="multipart").status_code,
            403,
        )

        # Doctor uploads directly -> stamped with patient MRN, pushed to Orthanc, linked in Django
        f1.seek(0)
        self.as_doctor()
        res = self.c.post(
            "/api/imaging/orthanc-studies/upload/",
            {"patient": self.pt1.id, "body_part": "Chest", "description": "Baseline CT", "files": [f1, f2]},
            format="multipart",
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["uploaded_instances"], 2)
        self.assertEqual(res.data["skipped_files"], 1)
        self.assertEqual(len(res.data["studies"]), 1)
        self.assertEqual(res.data["studies"][0]["patient"], self.pt1.id)
        self.assertEqual(res.data["studies"][0]["body_part"], "Chest")
        self.assertEqual(res.data["studies"][0]["description"], "Baseline CT")
        self.assertEqual(res.data["studies"][0]["series"][0]["num_instances"], 2)

        # Confirm every blob sent to Orthanc had its DICOM PatientID rewritten to patient.mrn
        self.assertEqual(len(uploaded_blobs), 2)
        for url, blob in uploaded_blobs:
            self.assertTrue(url.endswith("/instances"))
            ds = pydicom.dcmread(io.BytesIO(blob))
            self.assertEqual(ds.PatientID, self.pt1.mrn)
            self.assertEqual(ds.StudyInstanceUID, "1.2.840.777")

    @patch("imaging.sync.requests.Session")
    def test_orthanc_auto_sync_matches_by_mrn(self, session):
        api = session.return_value.__enter__.return_value
        studies_resp = Mock()
        studies_resp.json.return_value = [
            {
                "ID": "cafe-0001",
                "PatientMainDicomTags": {"PatientID": self.pt1.mrn},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.888", "StudyDate": "20261206"},
            },
            {
                "ID": "cafe-0002",
                "PatientMainDicomTags": {"PatientID": "UNKNOWN-MRN"},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.889", "StudyDate": "20261206"},
            },
        ]
        series_resp = Mock()
        series_resp.json.return_value = [{
            "MainDicomTags": {"SeriesInstanceUID": "1.2.840.888.1", "Modality": "CT"},
            "Instances": ["i1"],
        }]
        api.get.side_effect = [studies_resp, series_resp]

        self.as_doctor()
        res = self.c.post("/api/imaging/orthanc-studies/auto-sync/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["synced_count"], 1)
        self.assertEqual(res.data["studies"][0]["patient"], self.pt1.id)

    @patch("imaging.sync.requests.Session")
    def test_delete_orthanc_study_removes_from_orthanc_and_db(self, session):
        from imaging.models import ImagingStudy

        self.as_doctor()
        self.c.post("/api/imaging/studies/", self.body("1.2.840.900"), format="json")
        self.assertTrue(ImagingStudy.objects.filter(orthanc_study_uid="1.2.840.900").exists())

        # Patient forbidden
        self.as_p1()
        self.assertEqual(self.c.delete("/api/imaging/orthanc-studies/abcd-1234/").status_code, 403)
        session.assert_not_called()

        api = session.return_value.__enter__.return_value
        info_resp = Mock()
        info_resp.json.return_value = {"ID": "abcd-1234", "MainDicomTags": {"StudyInstanceUID": "1.2.840.900"}}
        api.get.return_value = info_resp
        api.delete.return_value = Mock(status_code=200)

        self.as_doctor()
        res = self.c.delete("/api/imaging/orthanc-studies/abcd-1234/")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data["deleted_from_orthanc"])
        self.assertEqual(res.data["deleted_from_db"], 1)
        api.delete.assert_called_once()
        self.assertFalse(ImagingStudy.objects.filter(orthanc_study_uid="1.2.840.900").exists())

    @patch("imaging.sync.requests.Session")
    def test_orthanc_upload_accepts_headerless_dicom_and_allow_empty_batch(self, session):
        import io
        import pydicom
        from pydicom.dataset import Dataset
        from django.core.files.uploadedfile import SimpleUploadedFile

        # Build a DICOM dataset without Part-10 DICM preamble (common in older/TCIA datasets)
        ds = Dataset()
        ds.PatientID = "OLD-ID"
        ds.StudyInstanceUID = "1.2.840.778"
        ds.SeriesInstanceUID = "1.2.840.778.1"
        ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
        ds.SOPInstanceUID = "1.2.840.778.1.1"
        ds.Modality = "CT"
        ds.StudyDate = "20261206"
        buf = io.BytesIO()
        pydicom.dcmwrite(buf, ds, implicit_vr=True, little_endian=True)
        raw_no_preamble = buf.getvalue()
        self.assertNotEqual(raw_no_preamble[128:132], b"DICM")

        api = session.return_value.__enter__.return_value
        sent = []

        def fake_post(url, data=None, **kwargs):
            sent.append(data)
            r = Mock(ok=True, status_code=200)
            r.json.return_value = {"ID": "a111-1", "ParentStudy": "deadbeef-0002"}
            return r

        api.post.side_effect = fake_post
        s_resp = Mock()
        s_resp.json.return_value = {
            "ID": "deadbeef-0002",
            "PatientMainDicomTags": {"PatientID": self.pt1.mrn},
            "MainDicomTags": {"StudyInstanceUID": "1.2.840.778", "StudyDate": "20261206"},
        }
        ser_resp = Mock()
        ser_resp.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.778.1", "Modality": "CT"}, "Instances": ["a111-1"]}]
        api.get.side_effect = [s_resp, ser_resp]

        self.as_doctor()
        f = SimpleUploadedFile("000001.dcm", raw_no_preamble, content_type="application/dicom")
        res = self.c.post("/api/imaging/orthanc-studies/upload/", {"patient": self.pt1.id, "files": [f]}, format="multipart")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["uploaded_instances"], 1)
        stamped = pydicom.dcmread(io.BytesIO(sent[0]))
        self.assertEqual(stamped.PatientID, self.pt1.mrn)

        # allow_empty=1 returns cleanly when a folder chunk happens to contain only non-DICOM files
        txt = SimpleUploadedFile("notes.txt", b"hello world", content_type="text/plain")
        empty_res = self.c.post(
            "/api/imaging/orthanc-studies/upload/",
            {"patient": self.pt1.id, "allow_empty": "1", "files": [txt]},
            format="multipart",
        )
        self.assertEqual(empty_res.status_code, 201)
        self.assertEqual(empty_res.data["uploaded_instances"], 0)
        self.assertEqual(empty_res.data["skipped_files"], 1)

    def test_study_with_series_auto_fulfills_matching_imaging_order_and_links_visit(self):
        from datetime import timedelta
        from django.utils import timezone
        from appointments.models import Appointment
        from imaging.models import ImagingStudy
        from integration.models import Hl7Message
        from records.models import ClinicalOrder

        start = timezone.now() + timedelta(days=1)
        appt = Appointment.objects.create(
            patient=self.pt1, doctor=self.doctor, booked_by=self.dr,
            start_time=start, end_time=start + timedelta(minutes=30), reason="Follow-up",
        )
        self.as_doctor()
        ct_order = self.c.post(
            "/api/orders/",
            dict(patient=self.pt1.id, appointment=appt.id, order_type="imaging", modality="CT", body_part="Chest"),
            format="json",
        ).data["id"]
        mr_order = self.c.post(
            "/api/orders/",
            dict(patient=self.pt1.id, appointment=appt.id, order_type="imaging", modality="MR", body_part="Abdomen"),
            format="json",
        ).data["id"]

        # 1. Empty study (0 series) must NOT falsely complete any order
        self.as_admin()
        empty = self.c.post(
            "/api/imaging/studies/",
            dict(patient=self.pt1.id, appointment=appt.id, orthanc_study_uid="1.2.840.501", modality="CT", body_part="Chest", study_date="2026-12-09"),
            format="json",
        )
        self.assertEqual(empty.status_code, 201)
        self.assertEqual(ClinicalOrder.objects.get(pk=ct_order).status, "ordered")
        self.assertEqual(ClinicalOrder.objects.get(pk=mr_order).status, "ordered")

        # 2. Real CT study with series fulfills ONLY the CT order and dispatches HL7 ORU
        before_oru = Hl7Message.objects.filter(message_type="ORU").count()
        ct_study = self.c.post(
            "/api/imaging/studies/",
            {
                **self.body("1.2.840.502"),
                "appointment": appt.id,
                "modality": "CT",
                "body_part": "Chest",
            },
            format="json",
        )
        self.assertEqual(ct_study.status_code, 201)
        ct_obj = ClinicalOrder.objects.get(pk=ct_order)
        mr_obj = ClinicalOrder.objects.get(pk=mr_order)
        self.assertEqual(ct_obj.status, "completed")
        self.assertEqual(mr_obj.status, "ordered")
        res_text = ct_obj.results.get().result_text
        self.assertIn(f"Study #{ct_study.data['id']}", res_text)
        self.assertIn("120 slices", res_text)
        self.assertEqual(Hl7Message.objects.filter(message_type="ORU").count(), before_oru + 1)

        # 3. MR study uploaded without explicit appointment matches pending MR order & links its visit
        mr_study = self.c.post(
            "/api/imaging/studies/",
            dict(
                patient=self.pt1.id,
                orthanc_study_uid="1.2.840.503",
                modality="MR",
                body_part="Abdomen",
                study_date="2026-12-09",
                series_in=[dict(orthanc_series_uid="1.2.840.503.1", modality="MR", num_instances=48)],
            ),
            format="json",
        )
        self.assertEqual(mr_study.status_code, 201)
        self.assertEqual(ClinicalOrder.objects.get(pk=mr_order).status, "completed")
        self.assertEqual(ImagingStudy.objects.get(pk=mr_study.data["id"]).appointment_id, appt.id)

    @patch("imaging.sync.requests.Session")
    def test_upload_same_dicom_for_second_patient_remaps_uids_deterministically_across_chunks(self, session):
        import io
        import pydicom
        from pydicom.dataset import Dataset, FileMetaDataset
        from pydicom.uid import ExplicitVRLittleEndian
        from django.core.files.uploadedfile import SimpleUploadedFile
        from imaging.models import ImagingStudy

        def make_dcm(study_uid, series_uid, sop_uid):
            meta = FileMetaDataset()
            meta.MediaStorageSOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
            meta.MediaStorageSOPInstanceUID = sop_uid
            meta.TransferSyntaxUID = ExplicitVRLittleEndian
            ds = Dataset()
            ds.file_meta = meta
            ds.preamble = b"\0" * 128
            ds.PatientID = "DEMO"
            ds.StudyInstanceUID = study_uid
            ds.SeriesInstanceUID = series_uid
            ds.SOPClassUID = "1.2.840.10008.5.1.4.1.1.2"
            ds.SOPInstanceUID = sop_uid
            ds.Modality = "CT"
            ds.StudyDate = "20261209"
            buf = io.BytesIO()
            pydicom.dcmwrite(buf, ds)
            return buf.getvalue()

        # First patient already owns study 1.2.840.777
        self.as_doctor()
        self.assertEqual(self.c.post("/api/imaging/studies/", self.body("1.2.840.777"), format="json").status_code, 201)

        sent_datasets = []
        api = session.return_value.__enter__.return_value

        def fake_post(url, data=None, **kwargs):
            ds = pydicom.dcmread(io.BytesIO(data))
            sent_datasets.append(ds)
            r = Mock(ok=True, status_code=200)
            r.json.return_value = {"ID": f"inst-{len(sent_datasets)}", "ParentStudy": "deadbeef-0099"}
            return r

        api.post.side_effect = fake_post

        def fake_get(url, **kwargs):
            last = sent_datasets[-1]
            m = Mock()
            if url.endswith("/series"):
                m.json.return_value = [{
                    "MainDicomTags": {"SeriesInstanceUID": str(last.SeriesInstanceUID), "Modality": "CT"},
                    "Instances": [f"inst-{i + 1}" for i in range(len(sent_datasets))],
                }]
            else:
                m.json.return_value = {
                    "ID": "deadbeef-0099",
                    "PatientMainDicomTags": {"PatientID": self.pt2.mrn},
                    "MainDicomTags": {"StudyInstanceUID": str(last.StudyInstanceUID), "StudyDate": "20261209"},
                }
            return m

        api.get.side_effect = fake_get

        # Upload chunk 1 and chunk 2 of the SAME sample study for pt2
        c1 = SimpleUploadedFile("s1.dcm", make_dcm("1.2.840.777", "1.2.840.777.1", "1.2.840.777.1.1"))
        c2 = SimpleUploadedFile("s2.dcm", make_dcm("1.2.840.777", "1.2.840.777.1", "1.2.840.777.1.2"))
        r1 = self.c.post("/api/imaging/orthanc-studies/upload/", {"patient": self.pt2.id, "files": [c1]}, format="multipart")
        r2 = self.c.post("/api/imaging/orthanc-studies/upload/", {"patient": self.pt2.id, "files": [c2]}, format="multipart")
        self.assertEqual(r1.status_code, 201, r1.data)
        self.assertEqual(r2.status_code, 201, r2.data)

        # Both chunks must share the exact same deterministic remapped Study & Series UID (distinct from pt1)
        ds1, ds2 = sent_datasets
        self.assertNotEqual(str(ds1.StudyInstanceUID), "1.2.840.777")
        self.assertEqual(str(ds1.StudyInstanceUID), str(ds2.StudyInstanceUID))
        self.assertEqual(str(ds1.SeriesInstanceUID), str(ds2.SeriesInstanceUID))
        self.assertNotEqual(str(ds1.SOPInstanceUID), str(ds2.SOPInstanceUID))
        self.assertEqual(str(ds1.file_meta.MediaStorageSOPInstanceUID), str(ds1.SOPInstanceUID))
        self.assertEqual(str(ds1.PatientID), self.pt2.mrn)

        # Both patients now have independent studies in DB
        self.assertEqual(ImagingStudy.objects.get(orthanc_study_uid="1.2.840.777").patient_id, self.pt1.id)
        self.assertEqual(ImagingStudy.objects.get(orthanc_study_uid=str(ds1.StudyInstanceUID)).patient_id, self.pt2.id)

    @patch("imaging.sync.requests.Session")
    def test_sync_skips_conflicting_study_when_other_valid_studies_exist(self, session):
        from imaging.models import ImagingStudy

        self.as_doctor()
        self.c.post("/api/imaging/studies/", self.body("1.2.840.601"), format="json")

        api = session.return_value.__enter__.return_value
        find_resp = Mock()
        find_resp.json.return_value = [
            {
                "ID": "cafe-0601",
                "PatientMainDicomTags": {"PatientID": self.pt2.mrn},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.601", "StudyDate": "20261209"},
            },
            {
                "ID": "cafe-0602",
                "PatientMainDicomTags": {"PatientID": self.pt2.mrn},
                "MainDicomTags": {"StudyInstanceUID": "1.2.840.602", "StudyDate": "20261209"},
            },
        ]
        api.post.return_value = find_resp

        s1 = Mock()
        s1.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.601.1", "Modality": "CT"}, "Instances": ["i1"]}]
        s2 = Mock()
        s2.json.return_value = [{"MainDicomTags": {"SeriesInstanceUID": "1.2.840.602.1", "Modality": "MR"}, "Instances": ["i2"]}]
        api.get.side_effect = [s1, s2]

        res = self.c.post("/api/imaging/studies/sync/", {"mrn": self.pt2.mrn}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([row["orthanc_study_uid"] for row in res.data], ["1.2.840.602"])
        self.assertEqual(ImagingStudy.objects.get(orthanc_study_uid="1.2.840.601").patient_id, self.pt1.id)
        self.assertEqual(ImagingStudy.objects.get(orthanc_study_uid="1.2.840.602").patient_id, self.pt2.id)

    def test_annotations_notes_snapshot_and_record_link(self):
        import base64
        import tempfile
        from django.test import override_settings
        from records.models import MedicalRecord

        # 1x1 valid transparent PNG
        tiny_png_b64 = base64.b64encode(
            b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
            b"\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
        ).decode()

        with tempfile.TemporaryDirectory() as tmpdir, override_settings(PRIVATE_MEDIA_ROOT=tmpdir):
            self.as_doctor()
            st = self.c.post("/api/imaging/studies/", self.body("1.2.840.901"), format="json").data
            other_rec = MedicalRecord.objects.create(patient=self.pt2, doctor=self.doctor, notes="Other patient")

            # Reject linking another patient's MedicalRecord
            bad = self.c.put(
                f"/api/imaging/studies/{st['id']}/annotations/",
                {"series_uid": "s1", "annotations": [], "notes": "Bad", "record": other_rec.id},
                format="json",
            )
            self.assertEqual(bad.status_code, 400)

            # Save annotations + clinical notes + snapshot + auto-create MedicalRecord
            res = self.c.put(
                f"/api/imaging/studies/{st['id']}/annotations/",
                {
                    "series_uid": "s1",
                    "annotations": [{"annotationUID": "ann-1", "metadata": {"toolName": "Length"}}],
                    "notes": "12mm RUL nodule measured on axial slice",
                    "create_record": True,
                    "snapshot_data": f"data:image/png;base64,{tiny_png_b64}",
                },
                format="json",
            )
            self.assertEqual(res.status_code, 200, res.data)
            self.assertEqual(res.data["notes"], "12mm RUL nodule measured on axial slice")
            self.assertTrue(res.data["has_snapshot"])
            self.assertIsNotNone(res.data["record"])

            # Linked MedicalRecord exposes imaging_annotations + snapshot_url
            rec_data = self.c.get(f"/api/records/{res.data['record']}/").data
            self.assertEqual(len(rec_data["imaging_annotations"]), 1)
            self.assertEqual(rec_data["imaging_annotations"][0]["notes"], "12mm RUL nodule measured on axial slice")
            self.assertEqual(rec_data["imaging_annotations"][0]["annotation_count"], 1)

            # Owning patient can view snapshot; other patient gets 404
            self.as_p1()
            snap_ok = self.c.get(res.data["snapshot_url"])
            self.assertEqual(snap_ok.status_code, 200)
            self.assertEqual(snap_ok["Content-Type"], "image/png")
            self.as_p2()
            self.assertEqual(self.c.get(res.data["snapshot_url"]).status_code, 404)
