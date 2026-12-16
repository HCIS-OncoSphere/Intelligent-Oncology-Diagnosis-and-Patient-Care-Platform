
import importlib.util
import threading
from pathlib import Path

from django.db import close_old_connections, transaction
from django.db.models import Prefetch
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from accounts.permissions import IsAdminRole, IsPatientRole, IsStaffRole
from imaging.models import ImagingStudy
from records.models import MedicalRecord

from .inference import DEFAULT_BUNDLE_DIR, DEFAULT_DICOM_ROOT, _libs_ready, load_pilot_fixture_for_study, resolve_threshold, run_inference
from .models import AIFinding, AIModel, AIReport, AIReportReview
from .preprocessing import find_series_dirs, render_dicom_slice_png, render_orthanc_slice_png


class AIModelSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIModel
        fields = "__all__"
        read_only_fields = ["created_at"]


class AIModelViewSet(viewsets.ModelViewSet):
    """Staff can read the model registry; only admins register or change models."""

    queryset = AIModel.objects.order_by("-id")
    serializer_class = AIModelSerializer

    def get_permissions(self):
        return [IsStaffRole()] if self.action in ("list", "retrieve", "pipeline_status") else [IsAdminRole()]

    @action(detail=False, methods=["get"], url_path="pipeline-status")
    def pipeline_status(self, request):
        """Report local MONAI bundle and imaging library readiness."""
        libs = {pkg: importlib.util.find_spec(pkg) is not None for pkg in ("SimpleITK", "pydicom", "nibabel", "numpy")}
        ai_runtime_ok = _libs_ready()
        libs["monai"] = ai_runtime_ok
        libs["torch"] = ai_runtime_ok
        bundle_ready = DEFAULT_BUNDLE_DIR.exists() and (DEFAULT_BUNDLE_DIR / "models" / "model.pt").exists()
        dicom_ready = DEFAULT_DICOM_ROOT.exists()
        return Response({
            "bundle_ready": bundle_ready,
            "dicom_root_ready": dicom_ready,
            "libs": libs,
            "live_inference_ready": bundle_ready and dicom_ready and ai_runtime_ok,
        })


class FindingSerializer(serializers.ModelSerializer):
    class Meta:
        model = AIFinding
        fields = [
            "id",
            "label",
            "confidence",
            "slice_index",
            "instance_number",
            "sop_instance_uid",
            "approx_diameter_mm",
            "location_json",
            "review_status",
            "edited_text",
        ]
        read_only_fields = ["review_status", "edited_text"]


class ReviewLogSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.SerializerMethodField()

    class Meta:
        model = AIReportReview
        fields = ["id", "reviewer", "reviewer_name", "action", "comment", "created_at"]

    def get_reviewer_name(self, obj) -> str:
        return obj.reviewer.get_full_name() or obj.reviewer.username


class ReportSerializer(serializers.ModelSerializer):
    findings = FindingSerializer(many=True, read_only=True)
    findings_in = FindingSerializer(many=True, write_only=True, required=False)
    reviews = ReviewLogSerializer(many=True, read_only=True)
    study_description = serializers.SerializerMethodField()
    patient = serializers.IntegerField(source="study.patient_id", read_only=True)
    patient_name = serializers.SerializerMethodField()
    patient_mrn = serializers.CharField(source="study.patient.mrn", read_only=True)
    model_name = serializers.CharField(source="model.name", read_only=True)
    model_version = serializers.CharField(source="model.version_tag", read_only=True)
    confidence = serializers.FloatField(source="overall_confidence", read_only=True)
    reviewed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = AIReport
        fields = [
            "id",
            "study",
            "study_description",
            "patient",
            "patient_name",
            "patient_mrn",
            "model",
            "model_name",
            "model_version",
            "record",
            "status",
            "job_status",
            "overall_confidence",
            "confidence",
            "confidence_threshold",
            "summary",
            "heatmap_path",
            "error_message",
            "reviewed_by",
            "reviewed_by_name",
            "reviewed_at",
            "created_at",
            "findings",
            "findings_in",
            "reviews",
        ]
        read_only_fields = [
            "record",
            "status",
            "job_status",
            "error_message",
            "reviewed_by",
            "reviewed_at",
            "created_at",
        ]

    def get_study_description(self, obj) -> str:
        if obj.study.description:
            return obj.study.description
        parts = [obj.study.modality, obj.study.body_part]
        return " · ".join(p for p in parts if p) or f"Study #{obj.study_id}"

    def get_patient_name(self, obj) -> str:
        u = obj.study.patient.user
        return u.get_full_name() or u.username

    def get_reviewed_by_name(self, obj) -> str | None:
        if not obj.reviewed_by:
            return None
        return obj.reviewed_by.get_full_name() or obj.reviewed_by.username

    @transaction.atomic
    def create(self, data):
        fs = data.pop("findings_in", [])
        rep = AIReport.objects.create(**data)
        for f in fs:
            AIFinding.objects.create(report=rep, **f)
        return rep


class PatientFindingSerializer(serializers.ModelSerializer):
    text = serializers.SerializerMethodField()

    class Meta:
        model = AIFinding
        fields = ["id", "text", "slice_index", "approx_diameter_mm"]

    def get_text(self, obj) -> str:
        return obj.edited_text or obj.label


class PatientReportSerializer(serializers.ModelSerializer):
    findings = serializers.SerializerMethodField()
    study_description = serializers.SerializerMethodField()
    study_modality = serializers.CharField(source="study.modality", read_only=True)
    study_body_part = serializers.CharField(source="study.body_part", read_only=True)

    class Meta:
        model = AIReport
        fields = [
            "id",
            "study",
            "study_description",
            "study_modality",
            "study_body_part",
            "status",
            "summary",
            "created_at",
            "reviewed_at",
            "findings",
        ]
        read_only_fields = fields

    @extend_schema_field(PatientFindingSerializer(many=True))
    def get_findings(self, obj):
        kept = [f for f in obj.findings.all() if f.review_status != "rejected"]
        return PatientFindingSerializer(kept, many=True).data

    def get_study_description(self, obj) -> str:
        if obj.study.description:
            return obj.study.description
        parts = [obj.study.modality, obj.study.body_part]
        return " · ".join(p for p in parts if p) or f"Study #{obj.study_id}"


class AnalyzeIn(serializers.Serializer):
    study = serializers.PrimaryKeyRelatedField(queryset=ImagingStudy.objects.all())
    model = serializers.PrimaryKeyRelatedField(queryset=AIModel.objects.all(), required=False, allow_null=True)
    threshold = serializers.FloatField(min_value=0.0, max_value=1.0, required=False)
    async_run = serializers.BooleanField(required=False, default=True)
    dicom_dir = serializers.CharField(required=False, allow_blank=True)


class ReviewIn(serializers.Serializer):
    action = serializers.ChoiceField(choices=["accept", "reject", "edit"])
    comment = serializers.CharField(required=False, allow_blank=True)
    summary = serializers.CharField(required=False, allow_blank=True)
    finding_edits = serializers.ListField(child=serializers.DictField(), required=False)
    record = serializers.PrimaryKeyRelatedField(queryset=MedicalRecord.objects.all(), required=False, allow_null=True)


def _verified_series_for_study(study, requested_dir=None):
    """Select a single local series whose files all belong to the registered study."""
    root = DEFAULT_DICOM_ROOT.resolve()
    if requested_dir:
        candidate = Path(requested_dir).resolve()
        if not candidate.is_relative_to(root):
            return None
        candidates = [candidate]
    else:
        candidates = map(Path, find_series_dirs(root))

    try:
        import pydicom
    except ImportError:
        return None

    for folder in candidates:
        series_uid = None
        try:
            # The image reader can also consume extensionless files in this folder.
            files = [p for p in folder.iterdir() if p.is_file()]
            if not any(p.suffix.lower() == ".dcm" for p in files):
                continue
            for path in files:
                if not path.resolve().is_relative_to(root):
                    break
                header = pydicom.dcmread(
                    path,
                    stop_before_pixels=True,
                    specific_tags=["StudyInstanceUID", "SeriesInstanceUID"],
                )
                uid = getattr(header, "SeriesInstanceUID", None)
                if getattr(header, "StudyInstanceUID", None) != study.orthanc_study_uid or not uid:
                    break
                if series_uid is not None and series_uid != uid:
                    break
                series_uid = uid
            else:
                return str(folder)
        except (OSError, ValueError, EOFError, pydicom.errors.InvalidDicomError):
            continue
    return None


def _study_inference(study, model, threshold, dicom_dir):
    verified = _verified_series_for_study(study, dicom_dir)
    if dicom_dir and verified is None:
        raise serializers.ValidationError({
            "dicom_dir": "Select a matching series under the configured DICOM root."
        })

    # With no verified input, allow only the existing study-specific demo output.
    result = run_inference(
        study,
        model,
        threshold=threshold,
        dicom_dir=verified,
        allow_live=bool(verified),
    )
    if result.get("mode") == "monai_pilot_output":
        if load_pilot_fixture_for_study(study) is None:
            raise serializers.ValidationError("Live inference is unavailable for this study.")
        result["summary"] = "Saved demo output. " + result["summary"]
    return result


def _execute_background_inference(report_id, threshold, dicom_dir):
    close_old_connections()
    try:
        rep = AIReport.objects.select_related("study", "model").get(pk=report_id)
        out = _study_inference(rep.study, rep.model, threshold, dicom_dir)
        with transaction.atomic():
            rep.overall_confidence = out["overall_confidence"]
            rep.confidence_threshold = out["confidence_threshold"]
            rep.summary = out["summary"]
            rep.job_status = AIReport.JobStatus.COMPLETED
            rep.save(update_fields=["overall_confidence", "confidence_threshold", "summary", "job_status"])
            for f in out["findings"]:
                AIFinding.objects.create(report=rep, **f)
    except Exception as exc:
        AIReport.objects.filter(pk=report_id).update(
            job_status=AIReport.JobStatus.FAILED,
            error_message=str(exc)[:1000],
            summary=f"Background AI inference failed: {exc}",
        )
    finally:
        close_old_connections()


class ReportViewSet(viewsets.ModelViewSet):
    """AI reports stay Pending Review until a clinician accepts, edits or rejects them (F15/F16)."""

    serializer_class = ReportSerializer
    permission_classes = [IsStaffRole]
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        qs = (
            AIReport.objects.select_related("study", "study__patient__user", "model", "reviewed_by")
            .prefetch_related(
                Prefetch("findings", queryset=AIFinding.objects.order_by("id")),
                "reviews__reviewer",
            )
            .order_by("-id")
        )
        sid = self.request.query_params.get("study")
        pid = self.request.query_params.get("patient")
        st = self.request.query_params.get("status")
        if sid:
            qs = qs.filter(study_id=sid)
        if pid:
            qs = qs.filter(study__patient_id=pid)
        if st:
            qs = qs.filter(status=st)
        return qs

    @extend_schema(request=AnalyzeIn, responses={201: ReportSerializer, 202: ReportSerializer, 400: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["post"])
    def analyze(self, request):
        """Run lung nodule detection on a study and store results as Pending Review."""
        s = AnalyzeIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data

        model = d.get("model") or AIModel.objects.order_by("-id").first()
        if model is None:
            return Response({"detail": "No AI model registered yet."}, status=400)

        study = d["study"]
        thresh = resolve_threshold(model=model, explicit=d.get("threshold"))
        dicom_dir = (d.get("dicom_dir") or "").strip() or None

        # Refuse an invalid folder before creating a background job.
        if dicom_dir and _verified_series_for_study(study, dicom_dir) is None:
            raise serializers.ValidationError({
                "dicom_dir": "Select a matching series under the configured DICOM root."
            })

        if d.get("async_run"):
            rep = AIReport.objects.create(
                study=study,
                model=model,
                job_status=AIReport.JobStatus.RUNNING,
                confidence_threshold=thresh,
                summary="AI inference is running in the background. Refresh shortly for findings.",
            )
            t = threading.Thread(
                target=_execute_background_inference,
                args=(rep.id, thresh, dicom_dir),
                daemon=True,
            )
            transaction.on_commit(t.start)
            return Response(ReportSerializer(rep).data, status=202)

        with transaction.atomic():
            out = _study_inference(study, model, thresh, dicom_dir)
            rep = AIReport.objects.create(
                study=study,
                model=model,
                job_status=AIReport.JobStatus.COMPLETED,
                overall_confidence=out["overall_confidence"],
                confidence_threshold=out["confidence_threshold"],
                summary=out["summary"],
            )
            for f in out["findings"]:
                AIFinding.objects.create(report=rep, **f)

        return Response(ReportSerializer(rep).data, status=201)

    @extend_schema(request=ReviewIn, responses={200: ReportSerializer, 400: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"])
    @transaction.atomic
    def review(self, request, pk=None):
        """Clinician review endpoint: accept, edit, or reject an AI report."""
        rep = self.get_object()
        if rep.job_status in (AIReport.JobStatus.QUEUED, AIReport.JobStatus.RUNNING):
            return Response({"detail": "AI inference is still running."}, status=400)
        if rep.job_status == AIReport.JobStatus.FAILED:
            return Response({"detail": "Failed inference cannot be reviewed."}, status=400)
        if rep.status != AIReport.Status.PENDING:
            return Response({"detail": f"Report already {rep.status}."}, status=400)

        s = ReviewIn(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data

        record = d.get("record")
        if record and record.patient_id != rep.study.patient_id:
            return Response({"record": ["Medical record belongs to a different patient."]}, status=400)

        if d["action"] in ("accept", "edit") and record is None:
            candidates = MedicalRecord.objects.filter(patient_id=rep.study.patient_id)
            if rep.study.appointment_id:
                candidates = candidates.filter(appointment_id=rep.study.appointment_id)
            matches = list(candidates.order_by("pk")[:2])
            if len(matches) != 1:
                return Response({"record": ["Select a medical record for this patient. Create one first if needed."]}, status=400)
            record = matches[0]

        if d["action"] == "edit" and not d.get("finding_edits") and "summary" not in d:
            return Response({"detail": "Provide finding_edits and/or summary when editing."}, status=400)

        # Claim the pending review before changing findings or writing its audit entry.
        rep.status = {
            "accept": AIReport.Status.ACCEPTED,
            "edit": AIReport.Status.EDITED,
            "reject": AIReport.Status.REJECTED,
        }[d["action"]]
        claimed = AIReport.objects.filter(pk=rep.pk, status=AIReport.Status.PENDING).update(status=rep.status)
        if not claimed:
            return Response({"detail": "Report already reviewed."}, status=400)

        if d["action"] == "edit":
            for e in d.get("finding_edits", []):
                AIFinding.objects.filter(report=rep, pk=e.get("finding")).update(
                    edited_text=e.get("edited_text", ""),
                    review_status="edited",
                )
            if "summary" in d:
                rep.summary = d["summary"]
        elif d["action"] == "accept":
            rep.findings.update(review_status="accepted")
        else:
            rep.findings.update(review_status="rejected")

        if record and d["action"] in ("accept", "edit"):
            rep.record = record

        rep.reviewed_by = request.user
        rep.reviewed_at = timezone.now()
        rep.save()
        AIReportReview.objects.create(
            report=rep,
            reviewer=request.user,
            action=d["action"],
            comment=d.get("comment", ""),
        )
        rep = self.get_queryset().get(pk=rep.pk)
        return Response(ReportSerializer(rep).data)

    @extend_schema(
        parameters=[OpenApiParameter("slice", int), OpenApiParameter("wl", float), OpenApiParameter("ww", float)],
        responses={(200, "image/png"): OpenApiTypes.BINARY, 404: OpenApiTypes.OBJECT},
    )
    @action(detail=True, methods=["get"], url_path="slice-image")
    def slice_image(self, request, pk=None):
        """Render a single axial DICOM slice as PNG for AI box inspection (never modifies originals)."""
        rep = self.get_object()
        try:
            slice_idx = int(request.query_params.get("slice", 0))
            wl = float(request.query_params.get("wl", -600))
            ww = float(request.query_params.get("ww", 1500))
        except ValueError:
            return Response({"detail": "Invalid slice, wl, or ww parameter."}, status=400)

        dicom_dir = _verified_series_for_study(rep.study)
        source = "study"
        if dicom_dir:
            try:
                png_bytes, meta = render_dicom_slice_png(dicom_dir, slice_index=slice_idx, wl=wl, ww=ww)
            except Exception as exc:
                return Response({"detail": f"Unable to render DICOM slice: {exc}"}, status=500)
        else:
            import requests

            first_series = rep.study.series.order_by("id").first()
            series_uid = first_series.orthanc_series_uid if first_series else None
            try:
                png_bytes, meta = render_orthanc_slice_png(
                    rep.study.orthanc_study_uid,
                    series_uid=series_uid,
                    slice_index=slice_idx,
                    wl=wl,
                    ww=ww,
                )
                source = "orthanc"
            except (FileNotFoundError, ValueError, RuntimeError, requests.RequestException):
                return Response({"detail": "DICOM series not available locally or in Orthanc."}, status=404)
            except Exception as exc:
                return Response({"detail": f"Unable to render DICOM slice from Orthanc: {exc}"}, status=500)

        resp = HttpResponse(png_bytes, content_type="image/png")
        resp["X-Total-Slices"] = str(meta["total_slices"])
        resp["X-Slice-Index"] = str(meta["slice_index"])
        resp["X-Instance-Number"] = str(meta["instance_number"])
        resp["X-Image-Width"] = str(meta["width"])
        resp["X-Image-Height"] = str(meta["height"])
        resp["X-CDSS-Dicom-Source"] = source
        resp["Cache-Control"] = "private, max-age=60"
        return resp


class MyReportViewSet(viewsets.ReadOnlyModelViewSet):
    """Patients can view only their own completed, clinician-reviewed reports."""

    serializer_class = PatientReportSerializer
    permission_classes = [IsPatientRole]
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        return (
            AIReport.objects.filter(
                study__patient__user=self.request.user,
                status__in=[
                    AIReport.Status.ACCEPTED,
                    AIReport.Status.EDITED,
                ],
                job_status=AIReport.JobStatus.COMPLETED,
            )
            .select_related("study", "study__patient", "model")
            .prefetch_related(Prefetch("findings", queryset=AIFinding.objects.order_by("id")))
            .order_by("-reviewed_at", "-id")
        )
