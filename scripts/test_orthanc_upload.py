"""python scripts/test_orthanc_upload.py   (needs the cdss_service environment: pydicom, requests, numpy)"""
import io, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pydicom

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cdss_service"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_service import make_series        # builds a synthetic CT series
import orthanc_upload

GOT = []

class Fake(BaseHTTPRequestHandler):
    def do_POST(self):
        GOT.append((self.path, self.headers.get("Authorization"), self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b"{}")
    def log_message(self, *a): pass

class UploadTest(unittest.TestCase):
    def test_upload_rewrites_patient_id_on_the_copy_only(self):
        srv = HTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=srv.serve_forever, daemon=True).start()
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
            make_series(d, n=2); GOT.clear()
            self.assertEqual(orthanc_upload.main([d, "--dry-run", "--url", "http://127.0.0.1:1"]), 0)
        self.assertEqual(GOT, [])

if __name__ == "__main__":
    unittest.main()
