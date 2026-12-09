"""Orthanc <-> OncoSphere study discovery, patient linking, MRN sync, and stamped DICOM upload."""
import io
import re
import uuid
import zipfile
from datetime import date, datetime

import requests
from django.apps import apps
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from patients.models import Patient
from .models import ImagingSeries, ImagingStudy, MODALITIES

try:
    import pydicom
    from pydicom.dataset import FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, ImplicitVRLittleEndian, generate_uid
except ImportError:  # pragma: no cover - installed via requirements.txt
    pydicom = None
    FileMetaDataset = None
    ExplicitVRLittleEndian = ImplicitVRLittleEndian = generate_uid = None

MAX_ZIP_ENTRIES = 2000
MAX_ZIP_BYTES = 512 * 1024 * 1024  # 512 MB uncompressed safety cap per upload request


class RegistryConflict(APIException):
    status_code = 409
    default_detail = "An Orthanc UID is already registered to another patient or study."


class UploadValidationError(ValueError):
    """Raised when uploaded DICOM/ZIP content is invalid or empty."""


def _remapped_uid(kind, patient_id, original_uid):
    """Deterministic DICOM 2.25.<uint128> UID per (patient, original_uid) so chunked uploads merge into one study."""
    return f"2.25.{uuid.uuid5(uuid.NAMESPACE_OID, f'oncosphere:{kind}:p{patient_id}:{original_uid}').int}"


def _study_owned_by_other(study_uid_val, series_uid_val, patient_id, cache=None):
    key = (study_uid_val, series_uid_val)
    if cache is not None and key in cache:
        return cache[key]
    owned = (
        ImagingStudy.objects.filter(orthanc_study_uid=study_uid_val).exclude(patient_id=patient_id).exists()
        or ImagingSeries.objects.filter(orthanc_series_uid=series_uid_val).exclude(study__patient_id=patient_id).exists()
    )
    if cache is not None:
        cache[key] = owned
    return owned


def uid(value):
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
        raise ValueError("Invalid DICOM UID")
    return value


def _orthanc_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-fA-F0-9-]+", value):
        raise ValueError("Invalid Orthanc ID")
    return value


def modality(tags):
    value = tags.get("Modality", "OT")
    return value if value in dict(MODALITIES) else "OT"


def _format_dicom_date(raw):
    if not raw or not isinstance(raw, str):
        return ""
    raw = raw.strip()
    if len(raw) == 8 and raw.isdigit():
        try:
            return datetime.strptime(raw, "%Y%m%d").date().isoformat()
        except ValueError:
            return ""
    return ""


def _dicom_patient_name(patient):
    user = patient.user
    first = (user.first_name or "").strip()
    last = (user.last_name or "").strip()
    if last and first:
        raw = f"{last}^{first}"
    else:
        raw = first or last or (user.username or patient.mrn)
    # Remove DICOM control / delimiter chars except '^'
    cleaned = re.sub(r"[\r\n\t\\]+", " ", raw).strip()
    return (cleaned or patient.mrn)[:64]


def _patient_display_name(patient):
    user = patient.user
    return user.get_full_name() or user.username


def _extract_body_part(series_entries):
    for entry in series_entries:
        tags = entry.get("MainDicomTags") or {}
        bp = (tags.get("BodyPartExamined") or "").strip()
        if bp:
            return bp[:100]
    return ""


def study_date(api, base, tags, series_entries):
    parsed = _format_dicom_date(tags.get("StudyDate"))
    if parsed:
        return date.fromisoformat(parsed)

    # De-identified studies can omit StudyDate while keeping dates on the slices.
    for entry in series_entries:
        if not entry["Instances"]:
            continue
        instance_id = _orthanc_id(entry["Instances"][0])
        response = api.get(
            f"{base}/instances/{instance_id}/simplified-tags",
            timeout=(5, 30), allow_redirects=False,
        )
        response.raise_for_status()
        instance_tags = response.json()
        for key in ("AcquisitionDate", "SeriesDate", "ContentDate"):
            parsed = _format_dicom_date(instance_tags.get(key))
            if parsed:
                return date.fromisoformat(parsed)

    if series_entries:
        return timezone.localdate()

    raise ValueError("Study and instance dates are missing")


def _fetch_study_payload(api, base, item):
    orthanc_id = _orthanc_id(item["ID"])
    response = api.get(f"{base}/studies/{orthanc_id}/series", timeout=(5, 30), allow_redirects=False)
    response.raise_for_status()
    series_entries = response.json()
    series = []
    for entry in series_entries:
        tags = entry["MainDicomTags"]
        series.append((uid(tags["SeriesInstanceUID"]), modality(tags), len(entry["Instances"])))
    tags = item["MainDicomTags"]
    fields = {
        "modality": series[0][1] if series else "OT",
        "body_part": _extract_body_part(series_entries),
        "description": (tags.get("StudyDescription") or "")[:200],
        "study_date": study_date(api, base, tags, series_entries),
    }
    return uid(tags["StudyInstanceUID"]), fields, series


def fulfill_matching_imaging_order(study, *, order_id=None):
    """Mark a matching pending imaging ClinicalOrder completed once real DICOM series exist.

    Also links study.appointment to the matched order's appointment when the study wasn't
    explicitly linked yet. Returns the fulfilled ClinicalOrder or None.
    """
    if not apps.is_installed("records"):
        return None
    series_rows = list(study.series.all())
    if not series_rows:
        return None

    ClinicalOrder = apps.get_model("records", "ClinicalOrder")
    OrderResult = apps.get_model("records", "OrderResult")

    pending = ClinicalOrder.objects.filter(
        patient_id=study.patient_id,
        order_type="imaging",
        status="ordered",
    ).order_by("ordered_at", "id")

    order = None
    if order_id is not None:
        order = pending.filter(pk=order_id).first()

    if order is None and study.appointment_id:
        appt_orders = pending.filter(appointment_id=study.appointment_id)
        order = appt_orders.filter(modality=study.modality).first() or appt_orders.filter(modality="").first()

    if order is None and study.modality:
        mod_orders = pending.filter(modality=study.modality)
        if study.appointment_id:
            order = mod_orders.filter(appointment_id__isnull=True).first()
        else:
            order = mod_orders.first()

    if order is None:
        return None

    if not study.appointment_id and order.appointment_id:
        study.appointment_id = order.appointment_id
        study.save(update_fields=["appointment"])

    total_slices = sum(s.num_instances for s in series_rows)
    label = " ".join(p for p in (study.modality, study.body_part or order.body_part) if p) or "Imaging"
    slices_txt = f" · {total_slices} slice{'s' if total_slices != 1 else ''}" if total_slices else ""
    result_text = f"{label} scan uploaded (Study #{study.id}{slices_txt})"

    OrderResult.objects.create(order=order, result_text=result_text)
    order.status = ClinicalOrder.Status.COMPLETED
    order.save(update_fields=["status"])
    return order


def _upsert_study(
    study_uid,
    fields,
    series,
    patient,
    user,
    *,
    appointment=None,
    body_part="",
    description="",
    allow_reassign=False,
    order_id=None,
):
    effective_fields = dict(fields)
    if body_part:
        effective_fields["body_part"] = body_part[:100]
    if description:
        effective_fields["description"] = description[:200]
    if appointment is not None:
        effective_fields["appointment"] = appointment

    with transaction.atomic():
        study, created = ImagingStudy.objects.get_or_create(
            orthanc_study_uid=study_uid,
            defaults={**effective_fields, "patient": patient, "uploaded_by": user},
        )
        update_fields = []
        if study.patient_id != patient.pk:
            if not allow_reassign:
                owner = _patient_display_name(study.patient)
                raise RegistryConflict(
                    f"This study is already linked to {owner} ({study.patient.mrn}). "
                    "Open Orthanc Sync to reassign it, or upload a new copy for this patient."
                )
            study.patient = patient
            update_fields.append("patient")
            if study.appointment_id and (appointment is None or appointment.patient_id != patient.pk):
                study.appointment = None
                update_fields.append("appointment")

        if not created:
            if appointment is not None and study.appointment_id != appointment.pk:
                study.appointment = appointment
                update_fields.append("appointment")
            if body_part and study.body_part != body_part[:100]:
                study.body_part = body_part[:100]
                update_fields.append("body_part")
            elif not study.body_part and effective_fields.get("body_part"):
                study.body_part = effective_fields["body_part"]
                update_fields.append("body_part")
            if description and study.description != description[:200]:
                study.description = description[:200]
                update_fields.append("description")
            if series and study.modality == "OT" and effective_fields["modality"] != "OT":
                study.modality = effective_fields["modality"]
                update_fields.append("modality")
            if update_fields:
                study.save(update_fields=list(dict.fromkeys(update_fields)))

        for series_uid, kind, count in series:
            row, _ = ImagingSeries.objects.get_or_create(
                orthanc_series_uid=series_uid,
                defaults={"study": study, "modality": kind, "num_instances": count},
            )
            if row.study_id != study.pk:
                raise RegistryConflict()
            if row.num_instances != count or row.modality != kind:
                row.num_instances, row.modality = count, kind
                row.save(update_fields=["num_instances", "modality"])
        if series:
            fulfill_matching_imaging_order(study, order_id=order_id)
    return study


def sync_studies(patient, user, *, appointment=None, order_id=None):
    base = settings.ORTHANC_URL.rstrip("/")
    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)
        response = api.post(f"{base}/tools/find", json={
            "Level": "Study", "Query": {"PatientID": patient.mrn}, "Expand": True,
        }, timeout=(5, 30), allow_redirects=False)
        response.raise_for_status()
        matches = []
        for item in response.json():
            if item["PatientMainDicomTags"]["PatientID"] != patient.mrn:
                continue
            matches.append(_fetch_study_payload(api, base, item))

    studies = []
    last_conflict = None
    for study_uid, fields, series in matches:
        try:
            studies.append(
                _upsert_study(
                    study_uid, fields, series, patient, user,
                    appointment=appointment,
                    order_id=order_id if not studies else None,
                )
            )
        except RegistryConflict as exc:
            last_conflict = exc
    if not studies and last_conflict is not None:
        raise last_conflict
    return studies


def list_orthanc_studies():
    """Return every study currently stored in Orthanc enriched with OncoSphere link status."""
    base = settings.ORTHANC_URL.rstrip("/")
    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)
        response = api.get(f"{base}/studies", params={"expand": ""}, timeout=(5, 30), allow_redirects=False)
        response.raise_for_status()
        raw_studies = response.json()

        orthanc_rows = []
        for item in raw_studies:
            oid = _orthanc_id(item["ID"])
            tags = item.get("MainDicomTags") or {}
            ptags = item.get("PatientMainDicomTags") or {}
            study_uid = (tags.get("StudyInstanceUID") or "").strip()

            s_resp = api.get(f"{base}/studies/{oid}/series", timeout=(5, 30), allow_redirects=False)
            s_resp.raise_for_status()
            series_entries = s_resp.json()

            modalities = []
            num_instances = 0
            for entry in series_entries:
                m = modality(entry.get("MainDicomTags") or {})
                if m not in modalities:
                    modalities.append(m)
                num_instances += len(entry.get("Instances") or [])

            orthanc_rows.append({
                "orthanc_id": oid,
                "study_uid": study_uid,
                "dicom_patient_id": (ptags.get("PatientID") or "").strip(),
                "dicom_patient_name": (ptags.get("PatientName") or "").strip(),
                "description": (tags.get("StudyDescription") or "").strip(),
                "study_date": _format_dicom_date(tags.get("StudyDate")),
                "accession_number": (tags.get("AccessionNumber") or "").strip(),
                "modality": modalities[0] if modalities else "OT",
                "modalities": modalities or ["OT"],
                "body_part": _extract_body_part(series_entries),
                "series_count": len(series_entries),
                "num_instances": num_instances,
            })

    study_uids = [r["study_uid"] for r in orthanc_rows if r["study_uid"]]
    existing = {
        s.orthanc_study_uid: s
        for s in ImagingStudy.objects.select_related("patient__user")
        .prefetch_related("series")
        .filter(orthanc_study_uid__in=study_uids)
    }
    dicom_pids = {r["dicom_patient_id"] for r in orthanc_rows if r["dicom_patient_id"]}
    patients_by_mrn = {
        p.mrn: p
        for p in Patient.objects.select_related("user").filter(mrn__in=dicom_pids)
    }

    results = []
    unlinked_count = 0
    auto_matchable_count = 0
    for row in orthanc_rows:
        linked = existing.get(row["study_uid"])
        if linked is not None:
            row["status"] = "linked"
            row["linked_study"] = {
                "id": linked.id,
                "patient_id": linked.patient_id,
                "patient_name": _patient_display_name(linked.patient),
                "patient_mrn": linked.patient.mrn,
                "appointment_id": linked.appointment_id,
                "body_part": linked.body_part,
                "description": linked.description,
                "study_date": linked.study_date.isoformat() if linked.study_date else "",
                "series_count": linked.series.count(),
            }
            row["suggested_patient"] = None
        else:
            unlinked_count += 1
            row["status"] = "unlinked"
            row["linked_study"] = None
            match = patients_by_mrn.get(row["dicom_patient_id"])
            if match is not None:
                auto_matchable_count += 1
                row["suggested_patient"] = {
                    "id": match.id,
                    "name": _patient_display_name(match),
                    "mrn": match.mrn,
                }
            else:
                row["suggested_patient"] = None
        results.append(row)

    # Unlinked studies first, then newest study_date first.
    results.sort(key=lambda r: (0 if r["status"] == "unlinked" else 1, -(int(r["study_date"].replace("-", "")) if r["study_date"] else 0)))
    return {
        "studies": results,
        "summary": {
            "total": len(results),
            "unlinked": unlinked_count,
            "linked": len(results) - unlinked_count,
            "auto_matchable": auto_matchable_count,
        },
    }


def link_orthanc_study(
    orthanc_id,
    patient,
    user,
    *,
    appointment=None,
    body_part="",
    description="",
    allow_reassign=False,
    update_orthanc_tags=False,
):
    """Link (or reassign) an existing Orthanc study to an OncoSphere patient without re-uploading."""
    oid = _orthanc_id(orthanc_id)
    base = settings.ORTHANC_URL.rstrip("/")
    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)

        if update_orthanc_tags:
            modify_payload = {
                "Replace": {
                    "PatientID": patient.mrn,
                    "PatientName": _dicom_patient_name(patient),
                },
                "Keep": ["StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID"],
                "Force": True,
                "Synchronous": True,
            }
            mod_resp = api.post(
                f"{base}/studies/{oid}/modify",
                json=modify_payload,
                timeout=(5, 120),
                allow_redirects=False,
            )
            mod_resp.raise_for_status()
            new_oid = _orthanc_id(mod_resp.json()["ID"])
            if new_oid != oid:
                del_resp = api.delete(f"{base}/studies/{oid}", timeout=(5, 30), allow_redirects=False)
                if del_resp.status_code not in (200, 204, 404):
                    del_resp.raise_for_status()
                oid = new_oid

        study_resp = api.get(f"{base}/studies/{oid}", timeout=(5, 30), allow_redirects=False)
        study_resp.raise_for_status()
        item = study_resp.json()
        study_uid, fields, series = _fetch_study_payload(api, base, item)

    return _upsert_study(
        study_uid,
        fields,
        series,
        patient,
        user,
        appointment=appointment,
        body_part=body_part,
        description=description,
        allow_reassign=allow_reassign,
    )


def auto_sync_matching_studies(user):
    """Link every Orthanc study whose DICOM PatientID matches an OncoSphere patient MRN."""
    base = settings.ORTHANC_URL.rstrip("/")
    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)
        response = api.get(f"{base}/studies", params={"expand": ""}, timeout=(5, 30), allow_redirects=False)
        response.raise_for_status()
        raw_studies = response.json()

        dicom_pids = {
            (item.get("PatientMainDicomTags") or {}).get("PatientID", "").strip()
            for item in raw_studies
        }
        dicom_pids.discard("")
        patients_by_mrn = {
            p.mrn: p
            for p in Patient.objects.select_related("user").filter(mrn__in=dicom_pids)
        }

        payloads = []
        for item in raw_studies:
            pid = (item.get("PatientMainDicomTags") or {}).get("PatientID", "").strip()
            patient = patients_by_mrn.get(pid)
            if patient is None:
                continue
            payloads.append((patient, _fetch_study_payload(api, base, item)))

    synced = []
    skipped_conflicts = 0
    for patient, (study_uid, fields, series) in payloads:
        try:
            synced.append(_upsert_study(study_uid, fields, series, patient, user))
        except RegistryConflict:
            skipped_conflicts += 1
    return {"studies": synced, "skipped_conflicts": skipped_conflicts}


def _iter_dicom_payloads(uploaded_files):
    """Yield (filename, raw_bytes) from uploaded DICOM files and/or .zip archives."""
    total_entries = 0
    total_bytes = 0
    for f in uploaded_files:
        name = getattr(f, "name", "") or "upload.dcm"
        raw = f.read()
        if not raw:
            continue
        if name.lower().endswith(".zip") or raw[:4] == b"PK\x03\x04":
            try:
                zf = zipfile.ZipFile(io.BytesIO(raw))
            except zipfile.BadZipFile:
                yield name, raw
                continue
            with zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    base_name = info.filename.rsplit("/", 1)[-1]
                    if info.filename.startswith("__MACOSX/") or base_name.startswith("."):
                        continue
                    total_entries += 1
                    total_bytes += info.file_size
                    if total_entries > MAX_ZIP_ENTRIES or total_bytes > MAX_ZIP_BYTES:
                        raise UploadValidationError("ZIP archive exceeds maximum allowed file count or uncompressed size.")
                    yield info.filename, zf.read(info)
        else:
            yield name, raw


def _stamp_dicom_bytes(raw, patient, filename="", conflict_cache=None):
    """Verify DICOM payload, stamp PatientID (MRN) & PatientName, and remap UIDs if owned by another patient.

    Returns (bytes_to_send, stamped_ok) or (None, False) if the file is not DICOM.
    Handles both standard Part-10 DICOMs and headerless (no-DICM-preamble) DICOMs.
    """
    if pydicom is None:
        has_magic = len(raw) > 132 and raw[128:132] == b"DICM"
        lower = (filename or "").lower()
        if has_magic or lower.endswith((".dcm", ".dicom", ".ima")):
            return raw, False
        return None, False

    ds = None
    try:
        ds = pydicom.dcmread(io.BytesIO(raw), force=False)
    except Exception:
        # Retry with force=True for real DICOM files that omit the 128-byte DICM preamble.
        try:
            ds = pydicom.dcmread(io.BytesIO(raw), force=True)
        except Exception:
            return None, False

    study_uid_val = str(getattr(ds, "StudyInstanceUID", "") or "").strip()
    series_uid_val = str(getattr(ds, "SeriesInstanceUID", "") or "").strip()
    if not study_uid_val or not series_uid_val:
        return None, False

    needs_remap = _study_owned_by_other(study_uid_val, series_uid_val, patient.pk, conflict_cache)
    if needs_remap:
        sop_uid_val = str(getattr(ds, "SOPInstanceUID", "") or "").strip() or f"{series_uid_val}:{filename}"
        ds.StudyInstanceUID = _remapped_uid("study", patient.pk, study_uid_val)
        ds.SeriesInstanceUID = _remapped_uid("series", patient.pk, series_uid_val)
        ds.SOPInstanceUID = _remapped_uid("sop", patient.pk, sop_uid_val)

    dicom_name = _dicom_patient_name(patient)
    if not dicom_name.isascii():
        ds.SpecificCharacterSet = "ISO_IR 192"
    ds.PatientID = patient.mrn
    ds.PatientName = dicom_name

    # Ensure Part-10 file meta so pydicom 3.x can always serialize headerless DICOMs cleanly.
    if getattr(ds, "file_meta", None) is None or not getattr(ds.file_meta, "TransferSyntaxUID", None):
        meta = getattr(ds, "file_meta", None) or FileMetaDataset()
        orig_implicit, orig_little = getattr(ds, "original_encoding", (True, True))
        if orig_implicit is None:
            orig_implicit = True
        meta.TransferSyntaxUID = ImplicitVRLittleEndian if orig_implicit else ExplicitVRLittleEndian
        if not getattr(meta, "MediaStorageSOPClassUID", None) and getattr(ds, "SOPClassUID", None):
            meta.MediaStorageSOPClassUID = ds.SOPClassUID
        if not getattr(meta, "MediaStorageSOPInstanceUID", None):
            meta.MediaStorageSOPInstanceUID = getattr(ds, "SOPInstanceUID", None) or generate_uid()
        ds.file_meta = meta
        if not getattr(ds, "preamble", None):
            ds.preamble = b"\0" * 128
    elif needs_remap:
        ds.file_meta.MediaStorageSOPInstanceUID = ds.SOPInstanceUID

    try:
        out = io.BytesIO()
        ds.save_as(out)
        return out.getvalue(), True
    except Exception:
        if needs_remap:
            raise RegistryConflict(
                "This DICOM study belongs to another patient and could not be re-encoded with a new Study UID."
            )
        # Exotic transfer syntax that pydicom can read but not re-encode: send raw and tag in Orthanc.
        return raw, False


def upload_dicom_files_to_orthanc(
    uploaded_files,
    patient,
    user,
    *,
    appointment=None,
    body_part="",
    description="",
    allow_empty=False,
    order_id=None,
):
    """Stamp uploaded DICOM files with patient MRN/name, push to Orthanc, and link in OncoSphere."""
    base = settings.ORTHANC_URL.rstrip("/")
    uploaded_instances = 0
    skipped_files = 0
    failed_files = []
    parent_study_ids = []
    seen_studies = set()
    unstamped_studies = set()
    conflict_cache = {}

    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)

        for filename, raw in _iter_dicom_payloads(uploaded_files):
            payload, stamped_ok = _stamp_dicom_bytes(
                raw, patient, filename=filename, conflict_cache=conflict_cache
            )
            if payload is None:
                skipped_files += 1
                continue
            resp = api.post(
                f"{base}/instances",
                data=payload,
                headers={"Content-Type": "application/dicom"},
                timeout=(5, 60),
                allow_redirects=False,
            )
            if resp.status_code == 400 and not stamped_ok:
                # Non-DICOM file that slipped past extension heuristic when pydicom wasn't used.
                skipped_files += 1
                continue
            if not resp.ok:
                failed_files.append(filename)
                continue
            data = resp.json()
            uploaded_instances += 1
            parent_study = data.get("ParentStudy")
            if parent_study:
                oid = _orthanc_id(parent_study)
                if oid not in seen_studies:
                    seen_studies.add(oid)
                    parent_study_ids.append(oid)
                if not stamped_ok:
                    unstamped_studies.add(oid)

        if uploaded_instances == 0:
            if failed_files:
                raise requests.RequestException("Orthanc rejected all uploaded DICOM instances.")
            if allow_empty:
                return {
                    "uploaded_instances": 0,
                    "skipped_files": skipped_files,
                    "failed_files": failed_files,
                    "studies": [],
                }
            raise UploadValidationError("No valid DICOM files were found in the upload.")

        # If any uploaded study couldn't be stamped in memory (e.g. exotic syntax), tag it in Orthanc.
        final_study_ids = []
        for oid in parent_study_ids:
            if oid in unstamped_studies:
                mod_resp = api.post(
                    f"{base}/studies/{oid}/modify",
                    json={
                        "Replace": {"PatientID": patient.mrn, "PatientName": _dicom_patient_name(patient)},
                        "Keep": ["StudyInstanceUID", "SeriesInstanceUID", "SOPInstanceUID"],
                        "Force": True,
                        "Synchronous": True,
                    },
                    timeout=(5, 120),
                    allow_redirects=False,
                )
                if mod_resp.ok and mod_resp.json().get("ID"):
                    new_oid = _orthanc_id(mod_resp.json()["ID"])
                    if new_oid != oid:
                        api.delete(f"{base}/studies/{oid}", timeout=(5, 30), allow_redirects=False)
                        oid = new_oid
            final_study_ids.append(oid)

        payloads = []
        for oid in final_study_ids:
            s_resp = api.get(f"{base}/studies/{oid}", timeout=(5, 30), allow_redirects=False)
            s_resp.raise_for_status()
            payloads.append(_fetch_study_payload(api, base, s_resp.json()))

    studies = []
    for idx, (study_uid, fields, series) in enumerate(payloads):
        studies.append(
            _upsert_study(
                study_uid,
                fields,
                series,
                patient,
                user,
                appointment=appointment,
                body_part=body_part,
                description=description,
                order_id=order_id if idx == 0 else None,
            )
        )

    return {
        "uploaded_instances": uploaded_instances,
        "skipped_files": skipped_files,
        "failed_files": failed_files,
        "studies": studies,
    }


def delete_orthanc_study(orthanc_id):
    """Permanently delete a study from Orthanc and remove any linked OncoSphere record."""
    oid = _orthanc_id(orthanc_id)
    base = settings.ORTHANC_URL.rstrip("/")
    with requests.Session() as api:
        api.auth = (settings.ORTHANC_USER, settings.ORTHANC_PASSWORD)
        info = api.get(f"{base}/studies/{oid}", timeout=(5, 30), allow_redirects=False)
        info.raise_for_status()
        study_uid = ((info.json().get("MainDicomTags") or {}).get("StudyInstanceUID") or "").strip()

        del_resp = api.delete(f"{base}/studies/{oid}", timeout=(5, 60), allow_redirects=False)
        del_resp.raise_for_status()

    deleted_db = 0
    if study_uid:
        qs = ImagingStudy.objects.filter(orthanc_study_uid=study_uid)
        deleted_db = qs.count()
        qs.delete()

    return {
        "orthanc_id": oid,
        "study_uid": study_uid,
        "deleted_from_orthanc": True,
        "deleted_from_db": deleted_db,
    }
