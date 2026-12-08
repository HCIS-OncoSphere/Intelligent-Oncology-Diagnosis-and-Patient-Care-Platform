"""Imaging module (owner: Aliaa). Phase 2 = study registry + viewer config.
Phase 3 = DICOMweb proxy, annotations, comparison."""
import re

import requests
from django.conf import settings
from django.http import StreamingHttpResponse
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsStaffRole

from patients.models import Patient
from .models import ImagingSeries, ImagingStudy, StudyAnnotation
from .sync import sync_studies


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

    def get_patient_name(self, obj):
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
        read_actions = ("list", "retrieve", "viewer_config")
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

    @action(detail=False, methods=["post"])
    def sync(self, request):
        mrn = request.data.get("mrn")
        if not isinstance(mrn, str) or not mrn.strip():
            return Response({"mrn": ["Enter the patient's MRN."]}, status=400)
        patient = Patient.objects.filter(mrn=mrn.strip()).first()
        if patient is None:
            return Response({"detail": "Patient not found."}, status=404)
        try:
            studies = sync_studies(patient, request.user)
        except (requests.RequestException, KeyError, ValueError, TypeError):
            return Response({"detail": "Orthanc returned unavailable or incomplete study data."}, status=502)
        if not studies:
            return Response({"detail": "No Orthanc studies match this MRN."}, status=404)
        return Response(self.get_serializer(studies, many=True).data)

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
        """Get or save Cornerstone3D measurements and annotations for a study/series."""
        st = self.get_object()
        if request.method == "GET":
            series_uid = (request.query_params.get("series_uid") or "").strip()
            obj = StudyAnnotation.objects.filter(study=st, series_uid=series_uid).first()
            return Response({
                "series_uid": series_uid,
                "annotations": obj.data if obj else [],
                "updated_at": obj.updated_at if obj else None,
            })

        series_uid = (request.data.get("series_uid") or "").strip()
        items = request.data.get("annotations")
        if not isinstance(items, list):
            return Response({"annotations": ["Must be a list of annotation objects."]}, status=400)
        obj, _ = StudyAnnotation.objects.update_or_create(
            study=st,
            series_uid=series_uid,
            defaults={"data": items, "created_by": request.user},
        )
        return Response({
            "series_uid": obj.series_uid,
            "annotations": obj.data,
            "updated_at": obj.updated_at,
        })


class OrthancStream:
    def __init__(self, response):
        self.response = response

    def __iter__(self):
        return self.response.iter_content(chunk_size=64 * 1024)

    def close(self):
        self.response.close()


class DicomWebProxyView(APIView):
    """Authorised DICOMweb proxy forwarding QIDO-RS / WADO-RS requests to Orthanc."""

    def perform_content_negotiation(self, request, force=False):
        # Orthanc DICOMweb clients send Accept: application/dicom+json or multipart/related;
        # bypass DRF renderer matching so requests aren't rejected with 406.
        return (self.get_renderers()[0], "application/json")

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
