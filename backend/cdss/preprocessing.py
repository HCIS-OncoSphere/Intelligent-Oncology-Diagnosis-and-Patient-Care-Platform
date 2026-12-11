"""DICOM preprocessing and volume preparation utilities (owner: Aya).

Supports both:
- CDSS AI inference pipeline (HU clipping, isotropic/target spacing resampling, NIfTI export)
- Aliaa's Cornerstone3D/VTK.js MPR & 3D volume preprocessing helpers

Safety rule: Original DICOM files are ONLY read; they are never modified or overwritten.
"""
import glob
import os
from pathlib import Path

DEFAULT_TARGET_SPACING = (0.703125, 0.703125, 1.25)
DEFAULT_HU_RANGE = (-1000, 400)


def _require_imaging_libs():
    try:
        import numpy as np
        import pydicom
        import SimpleITK as sitk
    except ImportError as exc:
        raise RuntimeError(
            "DICOM preprocessing requires SimpleITK, pydicom, and numpy. "
            "Install them via `pip install -r backend/requirements-ai.txt`."
        ) from exc
    return np, pydicom, sitk


def find_series_dirs(root):
    """Return sorted directories under `root` that contain `.dcm` files."""
    dirs = []
    for folder, _, files in os.walk(root):
        if any(f.lower().endswith(".dcm") for f in files):
            dirs.append(folder)
    return sorted(dirs)


def get_patient_id(series_dir):
    """Read PatientID from the first DICOM header in `series_dir` without loading pixels."""
    _, pydicom, _ = _require_imaging_libs()
    files = sorted(glob.glob(os.path.join(series_dir, "*.dcm")))
    if not files:
        raise FileNotFoundError(f"No DICOM (.dcm) files found in {series_dir}")
    return str(pydicom.dcmread(files[0], stop_before_pixels=True).PatientID)


def read_sorted_slice_headers(series_dir):
    """Read DICOM headers sorted along ImagePositionPatient[2] (inferior -> superior)."""
    np, pydicom, _ = _require_imaging_libs()
    files = glob.glob(os.path.join(series_dir, "*.dcm"))
    if not files:
        raise FileNotFoundError(f"No DICOM (.dcm) files found in {series_dir}")
    headers = [pydicom.dcmread(f, stop_before_pixels=True) for f in files]
    headers.sort(key=lambda d: float(d.ImagePositionPatient[2]))
    z_positions = np.array([float(d.ImagePositionPatient[2]) for d in headers], dtype=float)
    return headers, z_positions


def load_dicom_series(series_dir):
    """Load a DICOM series into a 3D HU volume without modifying original files.

    Returns:
        (volume_zyx, spacing_xyz, origin_xyz, meta)
    """
    np, _, sitk = _require_imaging_libs()
    reader = sitk.ImageSeriesReader()
    ids = reader.GetGDCMSeriesIDs(str(series_dir))
    if not ids:
        raise ValueError(f"No DICOM series found in {series_dir}")

    files = reader.GetGDCMSeriesFileNames(str(series_dir), ids[0])
    reader.SetFileNames(files)
    image = reader.Execute()

    # SimpleITK applies Rescale Slope/Intercept automatically -> Hounsfield Units (HU)
    volume = sitk.GetArrayFromImage(image).astype(np.int16)
    meta = {
        "series_dir": str(series_dir),
        "series_uid": ids[0],
        "num_slices": int(volume.shape[0]),
        "shape_zyx": tuple(int(x) for x in volume.shape),
        "spacing_xyz": tuple(float(x) for x in image.GetSpacing()),
        "origin_xyz": tuple(float(x) for x in image.GetOrigin()),
        "direction": tuple(float(x) for x in image.GetDirection()),
    }
    return volume, image.GetSpacing(), image.GetOrigin(), meta


def clip_hu(volume, lo=DEFAULT_HU_RANGE[0], hi=DEFAULT_HU_RANGE[1]):
    """Clip CT volume values to a Hounsfield Unit window (e.g. lung/soft-tissue)."""
    np, _, _ = _require_imaging_libs()
    return np.clip(volume, lo, hi).astype(np.int16)


def resample_volume(volume, spacing_xyz, new_spacing_xyz=DEFAULT_TARGET_SPACING, origin_xyz=(0.0, 0.0, 0.0)):
    """Resample a (z, y, x) volume to `new_spacing_xyz` using linear interpolation."""
    np, _, sitk = _require_imaging_libs()
    img = sitk.GetImageFromArray(volume.astype(np.float32))
    img.SetSpacing(spacing_xyz)
    img.SetOrigin(origin_xyz)

    old_size = np.array(img.GetSize(), dtype=float)
    new_size = np.round(old_size * np.array(spacing_xyz, dtype=float) / np.array(new_spacing_xyz, dtype=float)).astype(int)

    res = sitk.ResampleImageFilter()
    res.SetOutputSpacing(new_spacing_xyz)
    res.SetSize([int(s) for s in new_size])
    res.SetOutputOrigin(img.GetOrigin())
    res.SetOutputDirection(img.GetDirection())
    res.SetInterpolator(sitk.sitkLinear)
    res.SetDefaultPixelValue(-1000)
    out = res.Execute(img)
    return sitk.GetArrayFromImage(out).astype(np.int16)


def prepare_nifti_from_dicom(
    series_dir,
    out_nifti_path,
    target_spacing=DEFAULT_TARGET_SPACING,
    hu_range=DEFAULT_HU_RANGE,
):
    """Preprocess a DICOM series into a new NIfTI (.nii.gz) file, keeping spacing/origin.

    Original DICOM files in `series_dir` are never modified.
    """
    np, _, sitk = _require_imaging_libs()
    volume, spacing_xyz, origin_xyz, meta = load_dicom_series(series_dir)
    clipped = clip_hu(volume, lo=hu_range[0], hi=hu_range[1])
    resampled = resample_volume(clipped, spacing_xyz, new_spacing_xyz=target_spacing, origin_xyz=origin_xyz)

    out_path = Path(out_nifti_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    img = sitk.GetImageFromArray(resampled.astype(np.int16))
    img.SetSpacing(tuple(float(s) for s in target_spacing))
    img.SetOrigin(tuple(float(o) for o in origin_xyz))
    sitk.WriteImage(img, str(out_path))

    return {
        "nifti_path": str(out_path),
        "orig_shape_zyx": meta["shape_zyx"],
        "resampled_shape_zyx": tuple(int(x) for x in resampled.shape),
        "orig_spacing_xyz": meta["spacing_xyz"],
        "target_spacing_xyz": tuple(float(s) for s in target_spacing),
        "orig_origin_xyz": meta["origin_xyz"],
    }


def prepare_mpr_volume(series_dir, isotropic_spacing=(1.0, 1.0, 1.0), hu_window=(-1000, 400)):
    """Volume preprocessing helper for MPR (axial/sagittal/coronal) and 3D rendering.

    Designed for integration with Aliaa's Phase 3 DICOM viewer: returns a resampled
    isotropic volume normalized to [0.0, 1.0] plus plane dimensions and spacing metadata.
    """
    np, _, _ = _require_imaging_libs()
    volume, spacing_xyz, origin_xyz, meta = load_dicom_series(series_dir)
    clipped = clip_hu(volume, lo=hu_window[0], hi=hu_window[1])
    resampled = resample_volume(clipped, spacing_xyz, new_spacing_xyz=isotropic_spacing, origin_xyz=origin_xyz)
    lo, hi = float(hu_window[0]), float(hu_window[1])
    normalized = ((resampled.astype(np.float32) - lo) / max(1.0, hi - lo)).clip(0.0, 1.0)
    return {
        "volume_zyx": normalized,
        "shape_zyx": tuple(int(x) for x in normalized.shape),
        "spacing_xyz": tuple(float(s) for s in isotropic_spacing),
        "origin_xyz": tuple(float(o) for o in origin_xyz),
        "orig_meta": meta,
    }


def _require_slice_render_libs():
    try:
        import numpy as np
        import pydicom
    except ImportError as exc:
        raise RuntimeError("Slice PNG rendering requires pydicom and numpy.") from exc
    return np, pydicom


def _render_dataset_slice_png(ds, slice_index, total_slices, wl=-600.0, ww=1500.0):
    """Render an opened pydicom Dataset to 8-bit PNG bytes using CT Window/Level."""
    import io
    from PIL import Image

    np, _ = _require_slice_render_libs()
    arr = ds.pixel_array.astype(np.float32)
    slope = float(getattr(ds, "RescaleSlope", 1.0))
    intercept = float(getattr(ds, "RescaleIntercept", 0.0))
    hu = arr * slope + intercept

    lo = float(wl) - float(ww) / 2.0
    hi = float(wl) + float(ww) / 2.0
    scaled = np.clip((hu - lo) / max(1.0, hi - lo), 0.0, 1.0)
    img_u8 = (scaled * 255.0).astype(np.uint8)

    buf = io.BytesIO()
    Image.fromarray(img_u8, mode="L").save(buf, format="PNG")
    meta = {
        "slice_index": slice_index,
        "total_slices": total_slices,
        "instance_number": int(getattr(ds, "InstanceNumber", slice_index + 1)),
        "sop_instance_uid": str(getattr(ds, "SOPInstanceUID", "")),
        "width": int(img_u8.shape[1]),
        "height": int(img_u8.shape[0]),
    }
    return buf.getvalue(), meta


def render_dicom_slice_png(series_dir, slice_index=0, wl=-600.0, ww=1500.0):
    """Render a single axial DICOM slice to 8-bit PNG bytes using CT Window/Level.

    Original DICOM files are only read and never altered.
    """
    _, pydicom = _require_slice_render_libs()
    files = glob.glob(os.path.join(str(series_dir), "*.dcm"))
    if not files:
        raise FileNotFoundError(f"No DICOM (.dcm) files found in {series_dir}")

    pairs = []
    for f in files:
        ds_head = pydicom.dcmread(f, stop_before_pixels=True)
        z = float(getattr(ds_head, "ImagePositionPatient", [0.0, 0.0, 0.0])[2])
        pairs.append((z, f, ds_head))
    pairs.sort(key=lambda item: item[0])

    total = len(pairs)
    k = max(0, min(total - 1, int(slice_index)))
    _, path, _ = pairs[k]

    ds = pydicom.dcmread(path)
    return _render_dataset_slice_png(ds, slice_index=k, total_slices=total, wl=wl, ww=ww)


def _dicomweb_tag_value(entry, tag):
    val = (entry or {}).get(tag, {}).get("Value")
    return val[0] if isinstance(val, list) and val else None


def _valid_dicom_uid(value):
    import re
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
        raise ValueError("Invalid DICOM UID")
    return value


def render_orthanc_slice_png(study_uid, series_uid=None, slice_index=0, wl=-600.0, ww=1500.0):
    """Fetch a single axial DICOM slice from Orthanc and render it as CT-windowed PNG."""
    import io
    import re
    import requests
    from django.conf import settings

    _, pydicom = _require_slice_render_libs()
    study_uid = _valid_dicom_uid(study_uid)
    base = settings.ORTHANC_URL.rstrip("/")

    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)

        if not series_uid:
            r = api.get(f"{base}/dicom-web/studies/{study_uid}/series", timeout=(2, 10), allow_redirects=False)
            if r.status_code == 404:
                raise FileNotFoundError("Study not found in Orthanc.")
            r.raise_for_status()
            series_list = r.json() or []
            if not series_list:
                raise FileNotFoundError("No DICOM series found in Orthanc.")
            series_uid = _dicomweb_tag_value(series_list[0], "0020000E")

        series_uid = _valid_dicom_uid(series_uid)
        r = api.get(
            f"{base}/dicom-web/studies/{study_uid}/series/{series_uid}/metadata",
            timeout=(2, 15),
            allow_redirects=False,
        )
        if r.status_code == 404:
            raise FileNotFoundError("Series metadata not found in Orthanc.")
        r.raise_for_status()
        instances = r.json() or []
        if not instances:
            raise FileNotFoundError("No DICOM instances found in Orthanc.")

        def _sort_key(inst):
            pos = (inst.get("00200032") or {}).get("Value")
            if isinstance(pos, list) and len(pos) >= 3:
                try:
                    return (0, float(pos[2]))
                except (TypeError, ValueError):
                    pass
            try:
                return (1, float(_dicomweb_tag_value(inst, "00200013") or 0))
            except (TypeError, ValueError):
                return (1, 0.0)

        instances.sort(key=_sort_key)
        total = len(instances)
        k = max(0, min(total - 1, int(slice_index)))
        sop_uid = _valid_dicom_uid(_dicomweb_tag_value(instances[k], "00080018"))

        lookup = api.post(
            f"{base}/tools/lookup",
            data=sop_uid,
            timeout=(2, 10),
            allow_redirects=False,
        )
        lookup.raise_for_status()
        orthanc_inst_id = next(
            (item.get("ID") for item in (lookup.json() or []) if item.get("Type") == "Instance"),
            None,
        )
        if not orthanc_inst_id or not re.fullmatch(r"[a-fA-F0-9-]+", str(orthanc_inst_id)):
            raise FileNotFoundError("Instance not found in Orthanc.")

        dcm_resp = api.get(
            f"{base}/instances/{orthanc_inst_id}/file",
            timeout=(2, 15),
            allow_redirects=False,
        )
        dcm_resp.raise_for_status()

    ds = pydicom.dcmread(io.BytesIO(dcm_resp.content))
    return _render_dataset_slice_png(ds, slice_index=k, total_slices=total, wl=wl, ww=ww)


def world_boxes_to_findings(
    boxes_mm,
    scores,
    slice_headers,
    orig_origin,
    orig_spacing,
    threshold=0.5,
    image_shape_xy=(512, 512),
    label="nodule",
):
    """Convert MONAI RetinaNet 3D world boxes [cx,cy,cz,w,h,d] into slice/pixel findings.

    Produces both pixel coordinates (`box_px`) and 0..100 percentage coordinates
    (`box_pct`) compatible with the frontend `EmbeddedDicomViewer` SVG overlay.
    """
    import numpy as np

    ox, oy, _ = orig_origin[:3]
    psx, psy, _ = orig_spacing[:3]
    img_w, img_h = float(image_shape_xy[0]), float(image_shape_xy[1])

    z_positions = np.array([float(d.ImagePositionPatient[2]) for d in slice_headers], dtype=float)
    boxes_arr = np.array(boxes_mm, dtype=float).reshape(-1, 6) if len(boxes_mm) else np.zeros((0, 6))
    scores_arr = np.array(scores, dtype=float)

    findings = []
    for idx in np.argsort(-scores_arr):
        conf = float(scores_arr[idx])
        if conf < float(threshold):
            continue
        cx, cy, cz, w, h, d = boxes_arr[idx]
        k = int(np.abs(z_positions - cz).argmin())
        ds = slice_headers[k]

        px_x = round((cx - ox) / psx - w / psx / 2, 1)
        px_y = round((cy - oy) / psy - h / psy / 2, 1)
        px_w = round(w / psx, 1)
        px_h = round(h / psy, 1)

        box_px = {"x": px_x, "y": px_y, "w": px_w, "h": px_h}
        box_pct = {
            "x": round(max(0.0, min(100.0, (px_x / img_w) * 100.0)), 2),
            "y": round(max(0.0, min(100.0, (px_y / img_h) * 100.0)), 2),
            "w": round(max(0.5, min(100.0, (px_w / img_w) * 100.0)), 2),
            "h": round(max(0.5, min(100.0, (px_h / img_h) * 100.0)), 2),
        }

        findings.append({
            "label": label,
            "confidence": round(conf, 3),
            "slice_index": k,
            "instance_number": int(getattr(ds, "InstanceNumber", k + 1)),
            "sop_instance_uid": str(getattr(ds, "SOPInstanceUID", "")),
            "approx_diameter_mm": round(float((w + h + d) / 3.0), 1),
            "location_json": {
                "box_px": box_px,
                "box_pct": box_pct,
                "box_mm": [round(float(v), 2) for v in (cx, cy, cz, w, h, d)],
                "image_size_px": [int(img_w), int(img_h)],
                "slice_index": k,
                "instance_number": int(getattr(ds, "InstanceNumber", k + 1)),
                "sop_instance_uid": str(getattr(ds, "SOPInstanceUID", "")),
                "approx_diameter_mm": round(float((w + h + d) / 3.0), 1),
            },
        })
    return findings
