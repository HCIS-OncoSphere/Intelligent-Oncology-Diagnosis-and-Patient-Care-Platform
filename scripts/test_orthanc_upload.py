"""python scripts/test_orthanc_upload.py   (needs pydicom and requests)"""
import io
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pydicom
from pydicom.dataset import FileDataset, FileMetaDataset
from pydicom.uid import ExplicitVRLittleEndian, CTImageStorage, generate_uid

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cdss_service"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import orthanc_upload

try:
    from test_service import make_series  # builds a synthetic CT series when cdss_service is present
except ImportError:
    def make_series(folder, n=3):
        """Fallback synthetic CT series generator when cdss_service is not yet merged."""
        study_uid = generate_uid()
        series_uid = generate_uid()
        for i in range(n):
            meta = FileMetaDataset()
            meta.MediaStorageSOPClassUID = CTImageStorage
            meta.MediaStorageSOPInstanceUID = generate_uid()
            meta.TransferSyntaxUID = ExplicitVRLittleEndian

            ds = FileDataset(str(Path(folder) / f"slice_{i:03d}.dcm"), {}, file_meta=meta, preamble=b"\0" * 128)
            ds.PatientID = "MRN-TEST"
            ds.PatientName = "Test^Patient"
            ds.StudyInstanceUID = study_uid
            ds.SeriesInstanceUID = series_uid
            ds.SOPClassUID = CTImageStorage
            ds.SOPInstanceUID = meta.MediaStorageSOPInstanceUID
            ds.Modality = "CT"
            ds.InstanceNumber = i + 1
            ds.Rows = 4
            ds.Columns = 4
            ds.BitsAllocated = 16
            ds.BitsStored = 16
            ds.HighBit = 15
            ds.PixelRepresentation = 1
            ds.SamplesPerPixel = 1
            ds.PhotometricInterpretation = "MONOCHROME2"
            ds.PixelData = b"\x00\x00" * 16
            ds.save_as(str(Path(folder) / f"slice_{i:03d}.dcm"), write_like_original=False)

GOT = []


class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        GOT.append((self.path, self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


class UploadTest(unittest.TestCase):
    def test_upload_rewrites_patient_id_on_the_copy_only(self):
        srv = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as d:
            make_series(d, n=3)
            open(f"{d}/notes.txt", "w").write("not dicom")
            GOT.clear()
            code = orthanc_upload.main([d, "--patient-id", "MRN-1234", "--url", f"http://127.0.0.1:{srv.server_address[1]}", "--user", "u", "--password", "p"])
            on_disk = {pydicom.dcmread(str(f)).PatientID for f in Path(d).glob("*.dcm")}
        srv.shutdown()
        self.assertEqual(code, 0)
        self.assertEqual(len(GOT), 3)
        self.assertEqual({pydicom.dcmread(io.BytesIO(body)).PatientID for _, _, body in GOT}, {"MRN-1234"})
        self.assertEqual(on_disk, {"MRN-TEST"})                       # files on disk unchanged
        self.assertTrue(all(p == "/instances" and auth.startswith("Basic ") for p, auth, _ in GOT))

    def test_dry_run_sends_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            make_series(d, n=2)
            GOT.clear()
            self.assertEqual(orthanc_upload.main([d, "--dry-run", "--url", "http://127.0.0.1:1"]), 0)
        self.assertEqual(GOT, [])


if __name__ == "__main__":
    unittest.main()