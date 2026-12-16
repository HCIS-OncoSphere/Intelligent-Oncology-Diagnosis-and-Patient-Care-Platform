from django.conf import settings
from django.db import models


class AIModel(models.Model):
    """Registry entry for a trained or pretrained AI model used by CDSS."""

    name = models.CharField(max_length=100)
    version_tag = models.CharField(max_length=50, unique=True)
    framework = models.CharField(max_length=50)
    dataset_name = models.CharField(max_length=150)
    license = models.CharField(max_length=80, blank=True, default="Apache-2.0")
    confidence_threshold = models.FloatField(default=0.5)
    split_info = models.JSONField(default=dict, blank=True)
    metrics_json = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} ({self.version_tag})"


class AIReport(models.Model):
    """AI-generated diagnostic draft for an imaging study; requires clinician review."""

    class Status(models.TextChoices):
        PENDING = "pending_review", "Pending review"
        ACCEPTED = "accepted", "Accepted"
        EDITED = "edited", "Edited"
        REJECTED = "rejected", "Rejected"

    class JobStatus(models.TextChoices):
        QUEUED = "queued", "Queued"
        RUNNING = "running", "Running"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    study = models.ForeignKey("imaging.ImagingStudy", on_delete=models.CASCADE, related_name="ai_reports")
    model = models.ForeignKey(AIModel, on_delete=models.PROTECT, related_name="reports")
    record = models.ForeignKey("records.MedicalRecord", null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.PENDING)
    job_status = models.CharField(max_length=12, choices=JobStatus.choices, default=JobStatus.COMPLETED)
    overall_confidence = models.FloatField(default=0)
    confidence_threshold = models.FloatField(default=0.5)
    summary = models.TextField(blank=True)
    heatmap_path = models.CharField(max_length=255, blank=True)
    error_message = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"AIReport #{self.pk} (Study #{self.study_id}, {self.status})"


class AIFinding(models.Model):
    """Single localized finding detected by the AI model on a DICOM slice."""

    report = models.ForeignKey(AIReport, on_delete=models.CASCADE, related_name="findings")
    label = models.CharField(max_length=150)
    confidence = models.FloatField()
    slice_index = models.IntegerField(null=True, blank=True)
    instance_number = models.IntegerField(null=True, blank=True)
    sop_instance_uid = models.CharField(max_length=128, blank=True)
    approx_diameter_mm = models.FloatField(null=True, blank=True)
    location_json = models.JSONField(null=True, blank=True)
    review_status = models.CharField(max_length=15, default="pending_review")
    edited_text = models.TextField(blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return f"{self.label} ({self.confidence:.2f})"


class AIReportReview(models.Model):
    """Immutable audit trail of clinician review actions on an AIReport."""

    report = models.ForeignKey(AIReport, on_delete=models.CASCADE, related_name="reviews")
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    action = models.CharField(max_length=10)
    comment = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.action} on AIReport #{self.report_id} by {self.reviewer_id}"
