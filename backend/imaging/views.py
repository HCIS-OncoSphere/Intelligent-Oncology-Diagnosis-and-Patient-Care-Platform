"""Imaging module (owner: Aliaa). Phase 2 = study registry + viewer config.
Phase 3 = DICOMweb proxy, annotations, comparison."""
import base64
import re
import uuid
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.files.base import ContentFile
from django.http import HttpResponse, StreamingHttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsStaffRole
from appointments.models import Appointment
from patients.models import Patient
from records.models import MedicalRecord
from .models import ImagingSeries, ImagingStudy, StudyAnnotation
from .sync import (
    UploadValidationError,
    auto_sync_matching_studies,
    delete_orthanc_study,
    fulfill_matching_imaging_order,
    link_orthanc_study,
    list_orthanc_studies,
    sync_studies,
    upload_dicom_files_to_orthanc,
)


class SeriesSerializer(serializers.ModelSerializer):
    class Meta:
        model = ImagingSeries
        fields = ["id", "orthanc_series_uid", "modality", "num_instances"]


class StudySerializer(serializers.ModelSerializer):
    series = SeriesSerializer(many=True, read_only=True)
    series_in = SeriesSerializer(many=True, write_only=True, required=False)
    # read-only, so staff can see whose study it is without a second lookup
    patient_name = serializers.SerializerMethodField()
    patient_mrn = serializers.CharField(source="patient.mrn", read_only=True)

    class Meta:
        model = ImagingStudy
        fields = ["id", "patient", "patient_name", "patient_mrn", "appointment", "orthanc_study_uid", "modality",
                  "body_part", "description", "study_date", "series", "series_in"]

    def get_patient_name(self, obj) -> str:
        u = obj.patient.user
        return u.get_full_name() or u.username

    def validate(self, d):
        patient = d.get("patient", getattr(self.instance, "patient", None))
        appointment = d.get("appointment", getattr(self.instance, "appointment", None))
        if appointment is not None and patient is not None and appointment.patient_id != patient.id:
            raise serializers.ValidationError({"appointment": "Appointment does not belong to this patient."})
        return d

    def create(self, data):
        series = data.pop("series_in", [])
        study = ImagingStudy.objects.create(uploaded_by=self.context["request"].user, **data)
        for s in series:
            ImagingSeries.objects.create(study=study, **s)
        if series:
            fulfill_matching_imaging_order(study)
        return study

    def update(self, instance, data):
        # DRF refuses nested writes in the default update(); series are only registered at creation
        data.pop("series_in", None)
        return super().update(instance, data)


class StudyViewSet(viewsets.ModelViewSet):
    """Staff register and edit studies; patients can read their own."""
    serializer_class = StudySerializer
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_permissions(self):
        read_actions = ("list", "retrieve", "viewer_config", "snapshot")
        if self.action in read_actions or (self.action == "annotations" and self.request.method == "GET"):
            return super().get_permissions()
        return [IsStaffRole()]

    def get_queryset(self):
        qs = ImagingStudy.objects.select_related("patient__user").prefetch_related("series").order_by("-study_date", "-id")
        u = self.request.user
        appt = self.request.query_params.get("appointment")
        if appt:
            if not appt.isdigit():
                raise serializers.ValidationError({"appointment": ["Must be a whole number."]})
            qs = qs.filter(appointment_id=int(appt))
        if u.role not in ("admin", "clinical"):
            return qs.filter(patient__user=u)
        pid = self.request.query_params.get("patient")
        if pid:
            if not pid.isdigit():
                raise serializers.ValidationError({"patient": ["Must be a whole number."]})
            qs = qs.filter(patient_id=int(pid))
        return qs

    @extend_schema(request=inline_serializer("DicomStudySyncInput", fields={
        "mrn": serializers.CharField(),
        "appointment": serializers.IntegerField(required=False),
        "order_id": serializers.IntegerField(required=False),
    }), responses={200: StudySerializer(many=True), 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT, 502: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"])
    def sync(self, request):
        mrn = request.data.get("mrn")
        if not isinstance(mrn, str) or not mrn.strip():
            return Response({"mrn": ["Enter the patient's MRN."]}, status=400)
        patient = Patient.objects.filter(mrn=mrn.strip()).first()
        if patient is None:
            return Response({"detail": "Patient not found."}, status=404)
        appointment = None
        raw_appt = request.data.get("appointment")
        if raw_appt not in (None, ""):
            try:
                appt_id = int(raw_appt)
            except (TypeError, ValueError):
                return Response({"appointment": ["Must be a valid appointment ID."]}, status=400)
            appointment = Appointment.objects.filter(pk=appt_id).first()
            if appointment is None:
                return Response({"appointment": ["Appointment not found."]}, status=404)
            if appointment.patient_id != patient.id:
                return Response({"appointment": ["Appointment does not belong to this patient."]}, status=400)
        order_id = None
        raw_order = request.data.get("order_id")
        if raw_order not in (None, ""):
            try:
                order_id = int(raw_order)
            except (TypeError, ValueError):
                return Response({"order_id": ["Must be a valid order ID."]}, status=400)
        try:
            studies = sync_studies(patient, request.user, appointment=appointment, order_id=order_id)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response({"detail": "Orthanc returned unavailable or incomplete study data."}, status=502)
        if not studies:
            return Response({"detail": "No Orthanc studies match this MRN."}, status=404)
        return Response(self.get_serializer(studies, many=True).data)

    @extend_schema(responses=inline_serializer("DicomViewerConfig", fields={
        "study_uid": serializers.CharField(),
        "series_uids": serializers.ListField(child=serializers.CharField()),
        "dicomweb_root": serializers.CharField(),
        "read_only": serializers.BooleanField(),
    }))
    @action(detail=True, methods=["get"], url_path="viewer-config")
    def viewer_config(self, request, pk=None):
        """What the React viewer needs to open this study via the authorised Django DICOMweb proxy."""
        st = self.get_object()
        return Response({
            "study_uid": st.orthanc_study_uid,
            "series_uids": [s.orthanc_series_uid for s in st.series.all()],
            "dicomweb_root": "/api/imaging/dicom-web",
            "read_only": request.user.role == "patient",
        })

    @action(detail=True, methods=["get", "put", "post"], url_path="annotations")
    def annotations(self, request, pk=None):
        """Get or save Cornerstone3D measurements, clinical notes, snapshot, and MedicalRecord link."""
        st = self.get_object()

        def serialize_ann(obj, series_uid):
            has_snap = bool(obj and obj.snapshot)
            snap_url = (
                f"/api/imaging/studies/{st.id}/snapshot/?series_uid={quote(series_uid)}"
                if has_snap
                else None
            )
            return {
                "series_uid": series_uid,
                "annotations": obj.data if obj else [],
                "notes": obj.notes if obj else "",
                "record": obj.record_id if obj else None,
                "has_snapshot": has_snap,
                "snapshot_url": snap_url,
                "updated_at": obj.updated_at if obj else None,
            }

        if request.method == "GET":
            series_uid = (request.query_params.get("series_uid") or "").strip()
            obj = StudyAnnotation.objects.filter(study=st, series_uid=series_uid).first()
            return Response(serialize_ann(obj, series_uid))

        series_uid = (request.data.get("series_uid") or "").strip()
        existing = StudyAnnotation.objects.filter(study=st, series_uid=series_uid).first()

        items = request.data.get("annotations")
        if items is None:
            items = existing.data if existing else []
        elif not isinstance(items, list):
            return Response({"annotations": ["Must be a list of annotation objects."]}, status=400)

        notes = existing.notes if existing else ""
        if "notes" in request.data:
            notes = str(request.data.get("notes") or "").strip()

        record_id = existing.record_id if existing else None
        if "record" in request.data:
            raw_rec = request.data.get("record")
            if raw_rec in (None, ""):
                record_id = None
            else:
                try:
                    rec_pk = int(raw_rec)
                except (TypeError, ValueError):
                    return Response({"record": ["Must be a valid medical record ID."]}, status=400)
                rec = MedicalRecord.objects.filter(pk=rec_pk).first()
                if rec is None:
                    return Response({"record": ["Medical record not found."]}, status=404)
                if rec.patient_id != st.patient_id:
                    return Response({"record": ["Medical record belongs to a different patient."]}, status=400)
                record_id = rec.pk
        elif request.data.get("create_record"):
            doctor = getattr(request.user, "doctor", None)
            if doctor is None:
                return Response({"create_record": ["Only users with a doctor profile can create a medical record."]}, status=400)
            note_body = notes or f"Annotated {st.modality} {st.body_part or 'imaging'} ({st.study_date})"
            rec = MedicalRecord.objects.create(
                patient=st.patient,
                doctor=doctor,
                appointment=st.appointment,
                notes=note_body,
            )
            record_id = rec.pk

        obj, _ = StudyAnnotation.objects.update_or_create(
            study=st,
            series_uid=series_uid,
            defaults={
                "data": items,
                "notes": notes,
                "record_id": record_id,
                "created_by": request.user,
            },
        )

        snap_data = request.data.get("snapshot_data")
        if isinstance(snap_data, str) and snap_data.strip():
            raw_b64 = snap_data.strip()
            if raw_b64.startswith("data:image/png;base64,"):
                raw_b64 = raw_b64.split(",", 1)[1]
            try:
                png_bytes = base64.b64decode(raw_b64, validate=True)
            except Exception:
                return Response({"snapshot_data": ["Invalid base64 PNG image."]}, status=400)
            if len(png_bytes) > 5 * 1024 * 1024:
                return Response({"snapshot_data": ["Snapshot exceeds 5 MB limit."]}, status=400)
            if obj.snapshot:
                obj.snapshot.delete(save=False)
            obj.snapshot.save(f"study_{st.id}_{uuid.uuid4().hex[:8]}.png", ContentFile(png_bytes), save=True)

        return Response(serialize_ann(obj, series_uid))

    @action(detail=True, methods=["get"], url_path="snapshot")
    def snapshot(self, request, pk=None):
        """Serve the saved annotated PNG snapshot for this study/series."""
        st = self.get_object()
        series_uid = (request.query_params.get("series_uid") or "").strip()
        obj = StudyAnnotation.objects.filter(study=st, series_uid=series_uid).first()
        if not obj or not obj.snapshot:
            return Response({"detail": "No annotated snapshot saved."}, status=404)
        with obj.snapshot.open("rb") as f:
            return HttpResponse(f.read(), content_type="image/png")


class OrthancStream:
    def __init__(self, response):
        self.response = response

    def __iter__(self):
        return self.response.iter_content(chunk_size=64 * 1024)

    def close(self):
        self.response.close()


class DicomWebProxyView(APIView):
    """Authorised DICOMweb proxy forwarding QIDO-RS / WADO-RS requests to Orthanc."""

    permission_classes = [IsAuthenticated]

    def perform_content_negotiation(self, request, force=False):
        # Orthanc DICOMweb clients send Accept: application/dicom+json or multipart/related;
        # bypass DRF renderer matching so requests aren't rejected with 406.
        return (self.get_renderers()[0], "application/json")

    @extend_schema(
        description=(
            "Forwards QIDO-RS and WADO-RS reads. Patients can read only a registered study they own. "
            "Send the DICOMweb Accept media type for the resource you are retrieving."
        ),
        parameters=[OpenApiParameter("subpath", str, OpenApiParameter.PATH,
                                     description="DICOMweb resource path, e.g. studies/{StudyInstanceUID}/metadata.")],
        responses={
            (200, "application/dicom+json"): OpenApiTypes.ANY,
            (200, "application/dicom"): OpenApiTypes.BINARY,
            (200, "multipart/related"): OpenApiTypes.BINARY,
            (200, "application/octet-stream"): OpenApiTypes.BINARY,
            **dict.fromkeys((401, 403, 404, 502), OpenApiTypes.OBJECT),
        },
    )
    def get(self, request, subpath=""):
        return self._forward(request, subpath)

    def head(self, request, subpath=""):
        return self._forward(request, subpath)

    def _forward(self, request, subpath=""):
        user = request.user
        parts = subpath.rstrip("/").split("/")
        if parts[0] not in {"studies", "series", "instances"} or any(
            not re.fullmatch(r"[A-Za-z0-9]+(?:[.,_-][A-Za-z0-9]+)*", part) for part in parts
        ):
            return Response({"detail": "Unsupported DICOMweb path."}, status=403)
        if user.role not in ("admin", "clinical"):
            if parts[0] != "studies" or len(parts) < 2:
                return Response({"detail": "Patients may only access their own studies."}, status=403)
            if not ImagingStudy.objects.filter(orthanc_study_uid=parts[1], patient__user=user).exists():
                return Response({"detail": "Study not found."}, status=404)

        target = f"{settings.ORTHANC_URL.rstrip('/')}/dicom-web/{subpath}"
        try:
            upstream = requests.request(
                request.method, target, params=list(request.query_params.lists()),
                headers={"Accept": request.headers.get("Accept", "*/*"), "Accept-Encoding": "identity"},
                auth=(settings.ORTHANC_USER, settings.ORTHANC_PASSWORD),
                timeout=(5, 30), stream=True, allow_redirects=False,
            )
        except requests.RequestException:
            return Response({"detail": "Orthanc unreachable."}, status=502)
        if 300 <= upstream.status_code < 400:
            upstream.close()
            return Response({"detail": "Unexpected Orthanc redirect."}, status=502)
        response = StreamingHttpResponse(
            OrthancStream(upstream), status=upstream.status_code,
            content_type=upstream.headers.get("Content-Type", "application/octet-stream"),
        )
        response["Cache-Control"] = "private, no-store"
        if "Content-Length" in upstream.headers and "Content-Encoding" not in upstream.headers:
            response["Content-Length"] = upstream.headers["Content-Length"]
        return response


class DicomWebRootView(DicomWebProxyView):
    """Reject a bare proxy URL while keeping the resource route in the schema."""

    @extend_schema(exclude=True)
    def get(self, request):
        return super().get(request)


def _resolve_patient_and_appointment(data):
    raw_patient = data.get("patient")
    if raw_patient in (None, ""):
        return None, None, Response({"patient": ["Select a patient."]}, status=400)
    try:
        patient_id = int(raw_patient)
    except (TypeError, ValueError):
        return None, None, Response({"patient": ["Must be a valid patient ID."]}, status=400)

    patient = Patient.objects.select_related("user").filter(pk=patient_id).first()
    if patient is None:
        return None, None, Response({"detail": "Patient not found."}, status=404)

    appointment = None
    raw_appt = data.get("appointment")
    if raw_appt not in (None, ""):
        try:
            appt_id = int(raw_appt)
        except (TypeError, ValueError):
            return None, None, Response({"appointment": ["Must be a valid appointment ID."]}, status=400)
        appointment = Appointment.objects.filter(pk=appt_id).first()
        if appointment is None:
            return None, None, Response({"appointment": ["Appointment not found."]}, status=404)
        if appointment.patient_id != patient.id:
            return None, None, Response({"appointment": ["Appointment does not belong to this patient."]}, status=400)

    return patient, appointment, None


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


class OrthancStudiesView(APIView):
    """Staff-only live inventory of all studies in Orthanc and their OncoSphere link status."""
    permission_classes = [IsStaffRole]

    @extend_schema(responses={200: inline_serializer("OrthancInventory", fields={
        "studies": serializers.ListField(child=serializers.DictField()),
        "summary": serializers.DictField(child=serializers.IntegerField()),
    }), 502: OpenApiTypes.OBJECT})
    def get(self, request):
        try:
            payload = list_orthanc_studies()
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response(
                {"detail": "Could not reach Orthanc or read its study list. Check that Orthanc is running."},
                status=502,
            )
        return Response(payload)


class OrthancLinkView(APIView):
    """Link (or reassign) an existing Orthanc study to an OncoSphere patient without re-uploading."""
    permission_classes = [IsStaffRole]

    @extend_schema(request=inline_serializer("OrthancLinkInput", fields={
        "orthanc_id": serializers.CharField(),
        "patient": serializers.IntegerField(),
        "appointment": serializers.IntegerField(required=False, allow_null=True),
        "body_part": serializers.CharField(required=False, allow_blank=True),
        "description": serializers.CharField(required=False, allow_blank=True),
        "allow_reassign": serializers.BooleanField(required=False),
        "update_orthanc_tags": serializers.BooleanField(required=False),
    }), responses={200: StudySerializer, 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT, 502: OpenApiTypes.OBJECT})
    def post(self, request):
        orthanc_id = (request.data.get("orthanc_id") or "").strip()
        if not orthanc_id:
            return Response({"orthanc_id": ["Orthanc study ID is required."]}, status=400)

        patient, appointment, err = _resolve_patient_and_appointment(request.data)
        if err is not None:
            return err

        body_part = str(request.data.get("body_part") or "").strip()
        description = str(request.data.get("description") or "").strip()
        allow_reassign = _as_bool(request.data.get("allow_reassign", False))
        update_orthanc_tags = _as_bool(request.data.get("update_orthanc_tags", False))

        try:
            study = link_orthanc_study(
                orthanc_id,
                patient,
                request.user,
                appointment=appointment,
                body_part=body_part,
                description=description,
                allow_reassign=allow_reassign,
                update_orthanc_tags=update_orthanc_tags,
            )
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return Response({"detail": "Orthanc study not found."}, status=404)
            return Response({"detail": "Orthanc returned an error while linking this study."}, status=502)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response({"detail": "Orthanc returned unavailable or incomplete study data."}, status=502)

        return Response(StudySerializer(study, context={"request": request}).data)


class OrthancAutoSyncView(APIView):
    """Automatically link every Orthanc study whose DICOM PatientID matches an OncoSphere patient MRN."""
    permission_classes = [IsStaffRole]

    @extend_schema(request=None, responses={200: inline_serializer("OrthancAutoSyncResult", fields={
        "synced_count": serializers.IntegerField(),
        "skipped_conflicts": serializers.IntegerField(),
        "studies": StudySerializer(many=True),
    }), 502: OpenApiTypes.OBJECT})
    def post(self, request):
        try:
            result = auto_sync_matching_studies(request.user)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response({"detail": "Orthanc returned unavailable or incomplete study data."}, status=502)
        return Response({
            "synced_count": len(result["studies"]),
            "skipped_conflicts": result["skipped_conflicts"],
            "studies": StudySerializer(result["studies"], many=True, context={"request": request}).data,
        })


class OrthancUploadView(APIView):
    """Upload DICOM files (or .zip), stamp patient MRN & name, push to Orthanc, and link in OncoSphere."""
    permission_classes = [IsStaffRole]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(request={"multipart/form-data": inline_serializer("OrthancUploadInput", fields={
        "patient": serializers.IntegerField(),
        "appointment": serializers.IntegerField(required=False),
        "files": serializers.ListField(child=serializers.FileField()),
        "body_part": serializers.CharField(required=False, allow_blank=True),
        "description": serializers.CharField(required=False, allow_blank=True),
        "allow_empty": serializers.BooleanField(required=False),
        "order_id": serializers.IntegerField(required=False),
    })}, responses={201: inline_serializer("OrthancUploadResult", fields={
        "uploaded_instances": serializers.IntegerField(),
        "skipped_files": serializers.IntegerField(),
        "failed_files": serializers.ListField(child=serializers.CharField()),
        "studies": StudySerializer(many=True),
    }), 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT, 502: OpenApiTypes.OBJECT})
    def post(self, request):
        patient, appointment, err = _resolve_patient_and_appointment(request.data)
        if err is not None:
            return err

        files = request.FILES.getlist("files") or request.FILES.getlist("file")
        if not files:
            return Response({"files": ["Attach at least one DICOM (.dcm) or .zip file."]}, status=400)

        body_part = str(request.data.get("body_part") or "").strip()
        description = str(request.data.get("description") or "").strip()
        allow_empty = _as_bool(request.data.get("allow_empty", False))
        order_id = None
        raw_order = request.data.get("order_id")
        if raw_order not in (None, ""):
            try:
                order_id = int(raw_order)
            except (TypeError, ValueError):
                return Response({"order_id": ["Must be a valid order ID."]}, status=400)

        try:
            result = upload_dicom_files_to_orthanc(
                files,
                patient,
                request.user,
                appointment=appointment,
                body_part=body_part,
                description=description,
                allow_empty=allow_empty,
                order_id=order_id,
            )
        except UploadValidationError as exc:
            return Response({"detail": str(exc)}, status=400)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response({"detail": "Failed to upload DICOM files to Orthanc."}, status=502)

        return Response(
            {
                "uploaded_instances": result["uploaded_instances"],
                "skipped_files": result["skipped_files"],
                "failed_files": result["failed_files"],
                "studies": StudySerializer(result["studies"], many=True, context={"request": request}).data,
            },
            status=201,
        )


class OrthancStudyDeleteView(APIView):
    """Permanently delete a study from Orthanc and remove any linked OncoSphere record."""
    permission_classes = [IsStaffRole]

    @extend_schema(responses={200: inline_serializer("OrthancDeleteResult", fields={
        "orthanc_id": serializers.CharField(),
        "study_uid": serializers.CharField(allow_blank=True),
        "deleted_from_orthanc": serializers.BooleanField(),
        "deleted_from_db": serializers.IntegerField(),
    }), 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT, 502: OpenApiTypes.OBJECT})
    def delete(self, request, orthanc_id):
        try:
            result = delete_orthanc_study(orthanc_id)
        except ValueError:
            return Response({"detail": "Invalid Orthanc study ID."}, status=400)
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return Response({"detail": "Orthanc study not found."}, status=404)
            return Response({"detail": "Orthanc returned an error while deleting this study."}, status=502)
        except (requests.RequestException, KeyError, TypeError):
            return Response({"detail": "Could not reach Orthanc to delete this study."}, status=502)
        return Response(result)
