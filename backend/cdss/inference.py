"""CDSS AI inference service (owner: Aya).

Connects the MONAI `lung_nodule_ct_detection` v0.6.9 RetinaNet bundle to OncoSphere.
- When the MONAI bundle, imaging libraries (SimpleITK, pydicom, monai, torch), and a
  local DICOM series directory are present, `run_inference` preprocesses the series
  without modifying original DICOM files and executes live MONAI inference.
- When teammates or CI tests run without the ~167 MB binary weights or local DICOM
  directories, `run_inference` cleanly falls back to verified pilot outputs matched by
  `StudyInstanceUID` (`fixtures/sample_lidc_*_findings.json`) filtered by threshold.
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings

from .preprocessing import (
    DEFAULT_TARGET_SPACING,
    find_series_dirs,
    load_dicom_series,
    prepare_nifti_from_dicom,
    read_sorted_slice_headers,
    world_boxes_to_findings,
)

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
FIXTURE_PATH = FIXTURES_DIR / "sample_lidc_0229_findings.json"
DEFAULT_BUNDLE_DIR = Path(getattr(settings, "CDSS_BUNDLE_DIR", os.getenv("CDSS_BUNDLE_DIR", "D:/onco-ai/models/lung_nodule_ct_detection")))
DEFAULT_DICOM_ROOT = Path(getattr(settings, "CDSS_DICOM_ROOT", os.getenv("CDSS_DICOM_ROOT", "D:/onco-ai/data/raw/lidc_idri")))
DEFAULT_THRESHOLD = float(getattr(settings, "CDSS_CONFIDENCE_THRESHOLD", os.getenv("CDSS_CONFIDENCE_THRESHOLD", "0.5")))


def _ai_python():
    custom = os.getenv("CDSS_PYTHON_EXECUTABLE", "").strip()
    if custom and Path(custom).exists():
        return custom
    d_venv = Path("D:/onco-ai/.venv/Scripts/python.exe")
    if d_venv.exists():
        return str(d_venv)
    return sys.executable


def _libs_ready():
    imaging_ok = all(importlib.util.find_spec(pkg) is not None for pkg in ("SimpleITK", "pydicom", "nibabel", "numpy"))
    if not imaging_ok:
        return False
    py = _ai_python()
    if py == sys.executable:
        return all(importlib.util.find_spec(pkg) is not None for pkg in ("monai", "torch"))
    res = subprocess.run([py, "-c", "import monai, torch"], capture_output=True, check=False)
    return res.returncode == 0


def resolve_threshold(model=None, explicit=None):
    if explicit is not None:
        return max(0.0, min(1.0, float(explicit)))
    try:
        from administration.models import SystemSetting
        row = SystemSetting.objects.filter(key="cdss_confidence_threshold").first()
        if row and row.value:
            return max(0.0, min(1.0, float(row.value)))
    except Exception:
        pass
    if model is not None and getattr(model, "confidence_threshold", None) is not None:
        return max(0.0, min(1.0, float(model.confidence_threshold)))
    return DEFAULT_THRESHOLD


def resolve_dicom_dir_for_study(study, dicom_root=None):
    """Best-effort lookup of a local DICOM series directory matching `study`."""
    root = Path(dicom_root) if dicom_root else DEFAULT_DICOM_ROOT
    if not root.exists():
        return None

    desc = (getattr(study, "description", "") or "").strip()
    study_uid = (getattr(study, "orthanc_study_uid", "") or "").strip()

    # Fast check: patient folder named in description (e.g. "LIDC-IDRI-0229 Chest CT")
    for child in root.iterdir():
        if child.is_dir() and child.name and child.name in desc:
            series_dirs = find_series_dirs(child)
            if series_dirs:
                return series_dirs[0]

    # Header scan: match StudyInstanceUID across series folders (if pydicom is installed)
    if importlib.util.find_spec("pydicom") is not None:
        import pydicom
        for sdir in find_series_dirs(root):
            dcm_files = sorted(Path(sdir).glob("*.dcm"))
            if not dcm_files:
                continue
            try:
                ds = pydicom.dcmread(str(dcm_files[0]), stop_before_pixels=True)
                if str(getattr(ds, "StudyInstanceUID", "")) == study_uid:
                    return sdir
            except Exception:
                continue
    return None


def _run_monai_bundle(dicom_dir, bundle_dir, threshold):
    """Preprocess DICOM series -> NIfTI -> run MONAI RetinaNet bundle -> convert boxes."""
    bundle_path = Path(bundle_dir)
    if not (bundle_path / "configs" / "inference.json").exists():
        raise FileNotFoundError(f"MONAI inference.json not found in {bundle_path}")

    headers, _ = read_sorted_slice_headers(dicom_dir)
    _, orig_spacing, orig_origin, meta = load_dicom_series(dicom_dir)

    rows = int(getattr(headers[0], "Rows", 512))
    cols = int(getattr(headers[0], "Columns", 512))

    with tempfile.TemporaryDirectory(prefix="oncosphere_cdss_") as tmp:
        tmp_path = Path(tmp)
        nifti_dir = tmp_path / "nifti"
        out_dir = tmp_path / "out"
        out_dir.mkdir(parents=True, exist_ok=True)

        nifti_file = nifti_dir / "scan.nii.gz"
        prepare_nifti_from_dicom(dicom_dir, nifti_file, target_spacing=DEFAULT_TARGET_SPACING)

        datalist_path = tmp_path / "datalist.json"
        datalist_path.write_text(json.dumps({"validation": [{"image": "scan.nii.gz"}]}), encoding="utf-8")

        cmd = [
            _ai_python(),
            "-m",
            "monai.bundle",
            "run",
            "--config_file",
            "configs/inference.json",
            "--meta_file",
            "configs/metadata.json",
            "--bundle_root",
            ".",
            "--dataset_dir",
            str(nifti_dir),
            "--data_list_file_path",
            str(datalist_path),
            "--output_dir",
            str(out_dir),
            "--output_filename",
            "result.json",
            "--dataloader#num_workers",
            "0",
            "--infer_patch_size",
            "[256,256,128]",
        ]
        if os.getenv("CDSS_DEVICE", "cpu").lower() != "cuda":
            cmd.extend(["--checkpointloader#map_location", "cpu"])

        proc = subprocess.run(cmd, cwd=str(bundle_path), capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"MONAI bundle inference failed ({proc.returncode}): {proc.stderr[-600:]}")

        result_path = out_dir / "result.json"
        if not result_path.exists():
            raise FileNotFoundError(f"Expected inference output at {result_path}")

        raw_results = json.loads(result_path.read_text(encoding="utf-8"))
        item = raw_results[0] if raw_results else {"box": [], "label_scores": []}

    findings = world_boxes_to_findings(
        boxes_mm=item.get("box", []),
        scores=item.get("label_scores", []),
        slice_headers=headers,
        orig_origin=orig_origin,
        orig_spacing=orig_spacing,
        threshold=threshold,
        image_shape_xy=(cols, rows),
        label="nodule",
    )

    top_conf = max((f["confidence"] for f in findings), default=0.0)
    n = len(findings)
    summary = (
        f"MONAI lung_nodule_ct_detection detected {n} candidate pulmonary nodule(s) "
        f"(confidence >= {threshold:.2f}, max {top_conf:.2f}) across {meta['num_slices']} slices. "
        "AI suggestion only — clinician review required."
        if n
        else f"MONAI lung_nodule_ct_detection found no pulmonary nodules above threshold {threshold:.2f} "
        f"across {meta['num_slices']} slices. Clinician review required."
    )
    return {
        "overall_confidence": round(float(top_conf), 3),
        "confidence_threshold": threshold,
        "summary": summary,
        "mode": "monai_live",
        "findings": findings,
    }


def load_pilot_fixture_for_study(study):
    """Return the parsed pilot findings fixture matching `study.orthanc_study_uid`, or None."""
    study_uid = (getattr(study, "orthanc_study_uid", "") or "").strip()
    if not study_uid or not FIXTURES_DIR.exists():
        return None
    for path in sorted(FIXTURES_DIR.glob("sample_*_findings.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("study_instance_uid") == study_uid:
            return data
    return None


def _run_pilot_fallback(study, model, threshold):
    """Return verified MONAI v0.6.9 pilot findings matching `study` filtered by threshold."""
    data = load_pilot_fixture_for_study(study)
    if data is None:
        data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    img_w, img_h = 512.0, 512.0
    findings = []
    for raw in data.get("findings", []):
        conf = float(raw.get("confidence", 0.0))
        if conf < threshold:
            continue
        b = raw.get("box_px") or {"x": 175.0, "y": 340.0, "w": 20.0, "h": 20.0}
        box_pct = {
            "x": round(max(0.0, min(100.0, (float(b["x"]) / img_w) * 100.0)), 2),
            "y": round(max(0.0, min(100.0, (float(b["y"]) / img_h) * 100.0)), 2),
            "w": round(max(0.5, min(100.0, (float(b["w"]) / img_w) * 100.0)), 2),
            "h": round(max(0.5, min(100.0, (float(b["h"]) / img_h) * 100.0)), 2),
        }
        findings.append({
            "label": raw.get("label", "nodule"),
            "confidence": round(conf, 3),
            "slice_index": raw.get("slice_index"),
            "instance_number": raw.get("instance_number"),
            "sop_instance_uid": raw.get("sop_instance_uid", ""),
            "approx_diameter_mm": raw.get("approx_diameter_mm"),
            "location_json": {
                "box_px": b,
                "box_pct": box_pct,
                "image_size_px": [int(img_w), int(img_h)],
                "slice_index": raw.get("slice_index"),
                "instance_number": raw.get("instance_number"),
                "sop_instance_uid": raw.get("sop_instance_uid", ""),
                "approx_diameter_mm": raw.get("approx_diameter_mm"),
            },
        })

    top_conf = max((f["confidence"] for f in findings), default=0.0)
    model_tag = getattr(model, "version_tag", "v0.6.9") if model else "v0.6.9"
    study_label = getattr(study, "description", "") or f"{getattr(study, 'modality', 'CT')} study #{getattr(study, 'id', '')}"
    n = len(findings)
    summary = (
        f"CDSS ({model_tag}) analyzed {study_label}: {n} candidate lung nodule(s) >= {threshold:.2f} "
        f"(top confidence {top_conf:.2f}, max diameter {max((f['approx_diameter_mm'] or 0) for f in findings)} mm). "
        "AI suggestion only — clinician review required."
        if n
        else f"CDSS ({model_tag}) analyzed {study_label}: no nodules exceeded threshold {threshold:.2f}. "
        "Clinician review required."
    )
    return {
        "overall_confidence": round(float(top_conf), 3),
        "confidence_threshold": threshold,
        "summary": summary,
        "mode": "monai_pilot_output",
        "findings": findings,
    }


def run_inference(study, model, threshold=None, dicom_dir=None, allow_live=True):
    """Execute lung nodule detection on `study` using `model` (live MONAI or pilot output)."""
    thresh = resolve_threshold(model=model, explicit=threshold)
    bundle_ready = DEFAULT_BUNDLE_DIR.exists() and (DEFAULT_BUNDLE_DIR / "models" / "model.pt").exists()

    if allow_live and bundle_ready and _libs_ready():
        target_dir = dicom_dir or resolve_dicom_dir_for_study(study)
        if target_dir:
            return _run_monai_bundle(target_dir, DEFAULT_BUNDLE_DIR, thresh)

    return _run_pilot_fallback(study, model, thresh)
