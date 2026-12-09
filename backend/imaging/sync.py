"""Register Orthanc studies using the hospital MRN as the DICOM PatientID."""
import re
from datetime import datetime

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException

from .models import ImagingSeries, ImagingStudy, MODALITIES


class RegistryConflict(APIException):
    status_code = 409
    default_detail = "An Orthanc UID is already registered to another patient or study."


def uid(value):
    if not isinstance(value, str) or len(value) > 64 or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)*", value):
        raise ValueError("Invalid DICOM UID")
    return value


def modality(tags):
    value = tags.get("Modality", "OT")
    return value if value in dict(MODALITIES) else "OT"


def study_date(api, base, tags, series_entries):
    if tags.get("StudyDate"):
        return datetime.strptime(tags["StudyDate"], "%Y%m%d").date()

    # De-identified studies can omit StudyDate while keeping dates on the slices.
    for entry in series_entries:
        if not entry["Instances"]:
            continue
        instance_id = entry["Instances"][0]
        if not re.fullmatch(r"[a-fA-F0-9-]+", instance_id):
            raise ValueError("Invalid Orthanc instance ID")
        response = api.get(
            f"{base}/instances/{instance_id}/simplified-tags",
            timeout=(5, 30), allow_redirects=False,
        )
        response.raise_for_status()
        instance_tags = response.json()
        for key in ("AcquisitionDate", "SeriesDate", "ContentDate"):
            if instance_tags.get(key):
                return datetime.strptime(instance_tags[key], "%Y%m%d").date()

    if series_entries:
        return timezone.localdate()

    raise ValueError("Study and instance dates are missing")


def sync_studies(patient, user):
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
            orthanc_id = item["ID"]
            if not re.fullmatch(r"[a-fA-F0-9-]+", orthanc_id):
                raise ValueError("Invalid Orthanc ID")
            response = api.get(f"{base}/studies/{orthanc_id}/series", timeout=(5, 30), allow_redirects=False)
            response.raise_for_status()
            series_entries = response.json()
            series = []
            for entry in series_entries:
                tags = entry["MainDicomTags"]
                series.append((uid(tags["SeriesInstanceUID"]), modality(tags), len(entry["Instances"])))
            tags = item["MainDicomTags"]
            matches.append((uid(tags["StudyInstanceUID"]), {
                "modality": series[0][1] if series else "OT",
                "description": tags.get("StudyDescription", "")[:200],
                "study_date": study_date(api, base, tags, series_entries),
            }, series))

    studies = []
    with transaction.atomic():
        for study_uid, fields, series in matches:
            study, _ = ImagingStudy.objects.get_or_create(
                orthanc_study_uid=study_uid, defaults={**fields, "patient": patient, "uploaded_by": user},
            )
            if study.patient_id != patient.pk:
                raise RegistryConflict()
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
            studies.append(study)
    return studies