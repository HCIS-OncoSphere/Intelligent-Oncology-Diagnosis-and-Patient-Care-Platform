from pathlib import Path
import time
import urllib.request
import numpy as np
import pydicom
from pydicom.dataset import Dataset, FileMetaDataset
from pydicom.uid import (
    CTImageStorage,
    ExplicitVRLittleEndian,
    generate_uid,
)

OUT_DIR = Path(r"D:\HCIS project\ct_test_series")
ORTHANC_URL = "http://localhost:8042/instances"

NUM_SLICES = 112
ROWS = 256
COLS = 256
PIXEL_SPACING = [1.0, 1.0]      # mm (row, col)
SLICE_THICKNESS = 1.0           # mm
RESCALE_SLOPE = 1.0
RESCALE_INTERCEPT = -1024.0     # signed HU = stored_uint16 - 1024

OUT_DIR.mkdir(parents=True, exist_ok=True)

study_uid = generate_uid()
series_uid = generate_uid()
frame_of_ref_uid = generate_uid()
now_str = time.strftime("%Y%m%d")
time_str = time.strftime("%H%M%S")

yy, xx = np.mgrid[0:ROWS, 0:COLS].astype(np.float32)
cx, cy = COLS * 0.5, ROWS * 0.5
x_mm = (xx - cx) * PIXEL_SPACING[1]
y_mm = (yy - cy) * PIXEL_SPACING[0]

chest_outer = ((x_mm / 105.0) ** 2 + (y_mm / 82.0) ** 2) <= 1.0
chest_inner = ((x_mm / 92.0) ** 2 + (y_mm / 70.0) ** 2) <= 1.0

right_lung = (((x_mm - 38.0) / 34.0) ** 2 + ((y_mm + 5.0) / 46.0) ** 2) <= 1.0
left_lung = (((x_mm + 38.0) / 34.0) ** 2 + ((y_mm + 5.0) / 46.0) ** 2) <= 1.0
lungs = (right_lung | left_lung) & chest_inner
trachea = ((x_mm / 8.5) ** 2 + ((y_mm + 24.0) / 8.5) ** 2) <= 1.0

created_files = []

for z_idx in range(NUM_SLICES):
    z_mm = z_idx * SLICE_THICKNESS

    hu = np.full((ROWS, COLS), -1000.0, dtype=np.float32)
    hu[chest_outer] = 35.0
    hu[lungs] = -720.0
    hu[trachea] = -1000.0

    dist_nodule = np.sqrt(
        (x_mm - 40.0) ** 2
        + (y_mm + 4.0) ** 2
        + (z_mm - 55.0) ** 2
    )
    hu[dist_nodule <= 6.0] = 60.0

    stored = np.clip(hu - RESCALE_INTERCEPT, 0, 4095).astype(np.uint16)

    sop_uid = generate_uid()
    meta = FileMetaDataset()
    meta.FileMetaInformationVersion = b"\x00\x01"
    meta.MediaStorageSOPClassUID = CTImageStorage
    meta.MediaStorageSOPInstanceUID = sop_uid
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.ImplementationClassUID = generate_uid()

    ds = Dataset()
    ds.file_meta = meta
    ds.is_little_endian = True
    ds.is_implicit_VR = False

    ds.PatientName = "Omar^Hassan"
    ds.PatientID = "MRN-B58A70A9"
    ds.Modality = "CT"
    ds.StudyDescription = "CT Chest Live Test"
    ds.SeriesDescription = "Chest CT 1.0mm Axial"
    ds.BodyPartExamined = "CHEST"
    ds.StudyDate = now_str
    ds.SeriesDate = now_str
    ds.ContentDate = now_str
    ds.StudyTime = time_str
    ds.ContentTime = time_str
    ds.AccessionNumber = f"ACC-{time_str}"

    ds.StudyInstanceUID = study_uid
    ds.SeriesInstanceUID = series_uid
    ds.SOPClassUID = CTImageStorage
    ds.SOPInstanceUID = sop_uid
    ds.FrameOfReferenceUID = frame_of_ref_uid
    ds.InstanceNumber = z_idx + 1
    ds.SeriesNumber = 1
    ds.ImagePositionPatient = [-cx * PIXEL_SPACING[1], -cy * PIXEL_SPACING[0], z_mm]
    ds.ImageOrientationPatient = [1, 0, 0, 0, 1, 0]
    ds.SliceThickness = SLICE_THICKNESS
    ds.SliceLocation = z_mm
    ds.PixelSpacing = PIXEL_SPACING

    ds.SamplesPerPixel = 1
    ds.PhotometricInterpretation = "MONOCHROME2"
    ds.Rows = ROWS
    ds.Columns = COLS
    ds.BitsAllocated = 16
    ds.BitsStored = 12
    ds.HighBit = 11
    ds.PixelRepresentation = 0
    ds.RescaleSlope = RESCALE_SLOPE
    ds.RescaleIntercept = RESCALE_INTERCEPT
    ds.RescaleType = "HU"
    ds.PixelData = stored.tobytes()

    dcm_path = OUT_DIR / f"slice_{z_idx:03d}.dcm"
    pydicom.dcmwrite(str(dcm_path), ds, enforce_file_format=True)
    created_files.append(dcm_path)

print(f"Generated {len(created_files)} DICOM slices in {OUT_DIR}")

uploaded = 0
for path in created_files:
    req = urllib.request.Request(
        ORTHANC_URL,
        data=path.read_bytes(),
        headers={"Content-Type": "application/dicom"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        if resp.status in (200, 201):
            uploaded += 1

print(f"Uploaded {uploaded}/{len(created_files)} instances to {ORTHANC_URL}")