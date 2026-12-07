"""Upload a folder of DICOM files to Orthanc, optionally giving them a patient's MRN so OncoSphere can match them.

    pip install pydicom requests
    python scripts/orthanc_upload.py ./sample_ct --patient-id MRN-AB12CD34          # then click "Sync from Orthanc" in the app
    python scripts/orthanc_upload.py ./sample_ct --dry-run                          # only counts the files

Use public, de-identified datasets only (for example from The Cancer Imaging Archive). Never upload real patient data.
The original files on your disk are not changed: the new PatientID is set on a copy that is sent to Orthanc.
"""
import argparse
import io
import os
import sys
from pathlib import Path

import pydicom
import requests


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder")
    ap.add_argument("--patient-id", help="DICOM PatientID to write (use the patient's MRN from OncoSphere)")
    ap.add_argument("--url", default=os.getenv("ORTHANC_URL", "http://localhost:8042"))
    ap.add_argument("--user", default=os.getenv("ORTHANC_USER", "oncosphere"))
    ap.add_argument("--password", default=os.getenv("ORTHANC_PASSWORD", "change-me"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    files = [f for f in sorted(Path(a.folder).rglob("*")) if f.is_file()]
    sent = skipped = failed = 0
    for f in files:
        try:
            ds = pydicom.dcmread(str(f))
        except Exception:
            skipped += 1
            continue
        if a.patient_id:
            ds.PatientID = a.patient_id
        if a.dry_run:
            sent += 1
            continue
        buf = io.BytesIO()
        ds.save_as(buf)
        r = requests.post(f"{a.url.rstrip('/')}/instances", data=buf.getvalue(), headers={"Content-Type": "application/dicom"},
                          auth=(a.user, a.password), timeout=60)
        if r.ok:
            sent += 1
        else:
            failed += 1
            print(f"FAILED {f}: {r.status_code} {r.text[:120]}", file=sys.stderr)
    print(f"{'Would upload' if a.dry_run else 'Uploaded'} {sent} file(s); skipped {skipped} non-DICOM; failed {failed}.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
