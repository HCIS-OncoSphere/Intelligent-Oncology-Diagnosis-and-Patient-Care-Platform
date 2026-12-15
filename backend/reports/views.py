"""Reports. Feature F7: dashboards and CSV export.

Reports read the tables of other apps (billing, records). Those apps are imported only when
they are installed, so the reports keep working (with zeros for the missing parts) before they are merged.

  GET /api/reports/summary/?days=30   staff. Appointment numbers cover the last `days` days;
                                      patients and billing totals are all time.
  GET /api/reports/export/?type=invoices|appointments|patients       staff (CSV)
"""
import csv
from datetime import timedelta

from django.apps import apps
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsStaffRole
from appointments.models import Appointment
from patients.models import Patient

EXPORT_TYPES = ("invoices", "appointments", "patients", "diagnoses")


def _model(app_label, name):
    """Return another slice's model, or None while that app is not installed yet."""
    if not apps.is_installed(app_label):
        return None
    try:
        return apps.get_model(app_label, name)
    except LookupError:
        return None


def _cdss_report_model():
    """Find the CDSS AI report model once the cdss app is installed."""
    for name in ("AIReport", "CDSSReport", "InferenceReport", "DiagnosticReport", "Report"):
        m = _model("cdss", name)
        if m is not None:
            return m
    return None


def _counts(qs, field):
    return {k: n for k, n in qs.values_list(field).annotate(n=Count("id")).order_by(field)}


class SummaryView(APIView):
    """Aggregations for the dashboards (F7)."""
    permission_classes = [IsStaffRole]

    @extend_schema(
        parameters=[OpenApiParameter("days", int, default=30, description="Reporting window, clamped to 1–365 days.")],
        responses={200: OpenApiTypes.OBJECT, 400: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        try:
            days = max(1, min(365, int(request.query_params.get("days", 30))))
        except ValueError:
            return Response({"days": ["Must be a whole number of days."]}, status=400)
        now = timezone.now()
        since = now - timedelta(days=days)

        # every appointment number covers the chosen period: visits that started in the last `days` days.
        # Future bookings are counted separately in upcoming_appointments.
        appts = Appointment.objects.filter(start_time__gte=since, start_time__lt=now)
        per_day = (appts.annotate(d=TruncDate("start_time"))
                   .values("d").annotate(n=Count("id")).order_by("d"))
        per_doctor = (appts.exclude(status=Appointment.Status.CANCELLED)
                      .values("doctor_id", "doctor__user__first_name", "doctor__user__last_name", "doctor__user__username")
                      .annotate(n=Count("id")).order_by("-n"))
        # totals and the no-show rate come from the group-by results below, so they cost no extra queries
        by_status = _counts(appts, "status")
        by_gender = _counts(Patient.objects.all(), "gender")
        done = by_status.get(Appointment.Status.COMPLETED, 0) + by_status.get(Appointment.Status.NO_SHOW, 0)
        no_show_rate = round(by_status.get(Appointment.Status.NO_SHOW, 0) / done, 3) if done else 0

        data = {
            "period_days": days,
            "patients_total": sum(by_gender.values()),
            "patients_by_gender": by_gender,
            "patients_by_cancer_type": _counts(Patient.objects.exclude(cancer_type=""), "cancer_type"),
            "appointments_total": sum(by_status.values()),
            "appointments_by_status": by_status,
            "appointments_per_day": [{"date": r["d"].isoformat(), "count": r["n"]} for r in per_day],
            "appointments_by_doctor": [
                {"doctor": r["doctor_id"],
                 "name": f'{r["doctor__user__first_name"]} {r["doctor__user__last_name"]}'.strip()
                 or r["doctor__user__username"],
                 "count": r["n"]} for r in per_doctor],
            "upcoming_appointments": Appointment.objects.filter(start_time__gte=now, status=Appointment.Status.SCHEDULED).count(),
            "no_show_rate": no_show_rate,
            "top_diagnoses": [],
            "billing_by_icd10": [],
            "invoices_by_status": {},
            "revenue_collected": 0,
            "revenue_outstanding": 0,
            "revenue_by_month": [],
            "imaging_studies_total": 0,
            "imaging_studies_by_modality": {},
            "ai_reports_total": 0,
            "ai_reports_by_status": {},
            "ai_reports_reviewed": 0,
            "ai_acceptance_rate": 0,
            "modules": {
                "billing": apps.is_installed("billing"),
                "records": apps.is_installed("records"),
                "imaging": apps.is_installed("imaging"),
                "cdss": apps.is_installed("cdss"),
            },
        }
        # kept for older clients that read the 30-day key name from the guide
        data["appointments_per_day_30d"] = data["appointments_per_day"]

        RecordDiagnosis = _model("records", "RecordDiagnosis")
        if RecordDiagnosis is not None:
            top = (RecordDiagnosis.objects.values("icd10_code", "icd10_code__description")
                   .annotate(n=Count("id")).order_by("-n")[:5])
            data["top_diagnoses"] = [{"code": r["icd10_code"], "description": r["icd10_code__description"],
                                      "count": r["n"]} for r in top]

        Invoice, Payment = _model("billing", "Invoice"), _model("billing", "Payment")
        InvoiceItem = _model("billing", "InvoiceItem")
        if Invoice is not None and Payment is not None:
            inv_rows = list(
                Invoice.objects.values("status")
                .annotate(n=Count("id"), total=Sum("total_amount"))
                .order_by("status")
            )
            data["invoices_by_status"] = {r["status"]: r["n"] for r in inv_rows}
            billed_pending = next((r["total"] or 0 for r in inv_rows if r["status"] == "pending"), 0)
            pay_agg = Payment.objects.aggregate(
                collected=Sum("amount"),
                paid_on_pending=Sum("amount", filter=Q(invoice__status="pending")),
            )
            collected = pay_agg["collected"] or 0
            paid_on_pending = pay_agg["paid_on_pending"] or 0
            data["revenue_collected"] = collected
            data["revenue_outstanding"] = billed_pending - paid_on_pending  # what patients still owe
            months = (Payment.objects.annotate(m=TruncMonth("paid_at")).values("m")
                      .annotate(total=Sum("amount")).order_by("m"))
            data["revenue_by_month"] = [{"month": r["m"].strftime("%Y-%m"), "total": r["total"]} for r in months]
            if InvoiceItem is not None:
                icd_rows = (
                    InvoiceItem.objects.filter(icd10_code__isnull=False)
                    .exclude(invoice__status="cancelled")
                    .values("icd10_code", "icd10_code__description")
                    .annotate(
                        count=Count("id"),
                        invoice_count=Count("invoice_id", distinct=True),
                        total_billed=Sum("line_total"),
                    )
                    .order_by("-total_billed", "-count")[:5]
                )
                data["billing_by_icd10"] = [
                    {
                        "code": r["icd10_code"],
                        "description": r["icd10_code__description"],
                        "count": r["count"],
                        "invoice_count": r["invoice_count"],
                        "total_billed": r["total_billed"] or 0,
                    }
                    for r in icd_rows
                ]

        ImagingStudy = _model("imaging", "ImagingStudy")
        if ImagingStudy is not None:
            by_modality = _counts(ImagingStudy.objects.all(), "modality")
            data["imaging_studies_by_modality"] = by_modality
            data["imaging_studies_total"] = sum(by_modality.values())

        AIReport = _cdss_report_model()
        if AIReport is not None:
            status_field = next((f.name for f in AIReport._meta.fields if f.name in ("status", "review_status")), None)
            if status_field:
                raw_ai = _counts(AIReport.objects.all(), status_field)
                by_ai_status = {}
                for k, v in raw_ai.items():
                    key = str(k).lower() if k is not None else "unknown"
                    by_ai_status[key] = by_ai_status.get(key, 0) + v
                accepted = by_ai_status.get("accepted", 0) + by_ai_status.get("edited", 0)
                reviewed = accepted + by_ai_status.get("rejected", 0)
                data["ai_reports_by_status"] = by_ai_status
                data["ai_reports_total"] = sum(by_ai_status.values())
                data["ai_reports_reviewed"] = reviewed
                data["ai_acceptance_rate"] = round(accepted / reviewed, 3) if reviewed else 0
            else:
                data["ai_reports_total"] = AIReport.objects.count()
        return Response(data)


class ExportView(APIView):
    """CSV export: /api/reports/export/?type=invoices|appointments|patients|diagnoses"""
    permission_classes = [IsStaffRole]

    @extend_schema(
        parameters=[OpenApiParameter("type", str, enum=EXPORT_TYPES, default="appointments")],
        responses={(200, "text/csv"): OpenApiTypes.STR, 400: OpenApiTypes.OBJECT},
    )
    def get(self, request):
        kind = request.query_params.get("type", "appointments")
        if kind not in EXPORT_TYPES:
            return Response({"detail": f"Unknown type. Use one of: {', '.join(EXPORT_TYPES)}."}, status=400)
        Invoice = _model("billing", "Invoice")
        if kind == "invoices" and Invoice is None:
            return Response({"detail": "Invoices are not available yet (billing app not installed)."}, status=400)
        RecordDiagnosis = _model("records", "RecordDiagnosis")
        if kind == "diagnoses" and RecordDiagnosis is None:
            return Response({"detail": "Diagnoses are not available yet (records app not installed)."}, status=400)

        stamp = timezone.localtime().strftime("%Y%m%d")
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="{kind}_{stamp}.csv"'
        resp.write("﻿")  # BOM so Excel opens UTF-8 (Arabic names) correctly
        w = csv.writer(resp)
        if kind == "invoices":
            w.writerow(["invoice_number", "patient_mrn", "icd10_codes", "icd10_descriptions", "total", "status", "issue_date", "due_date"])
            for i in Invoice.objects.select_related("patient").prefetch_related("items__icd10_code").order_by("id"):
                seen_codes = []
                seen_descs = []
                for it in i.items.all():
                    if it.icd10_code_id and it.icd10_code_id not in seen_codes:
                        seen_codes.append(it.icd10_code_id)
                        seen_descs.append(f"{it.icd10_code_id}: {it.icd10_code.description}")
                w.writerow([
                    i.invoice_number, i.patient.mrn,
                    "; ".join(seen_codes), "; ".join(seen_descs),
                    i.total_amount, i.status, i.issue_date, i.due_date,
                ])
        elif kind == "appointments":
            w.writerow(["id", "patient_mrn", "patient_name", "doctor", "doctor_license", "start", "end", "status",
                        "reason"])
            appointments = Appointment.objects.select_related("patient__user", "doctor__user")
            # Clinical accounts are doctors, so their download should contain only their own schedule.
            if request.user.role == "clinical":
                appointments = appointments.filter(doctor__user=request.user)
            for a in appointments.order_by("start_time"):
                w.writerow([a.id, a.patient.mrn, a.patient.user.get_full_name() or a.patient.user.username,
                            str(a.doctor), a.doctor.license_no, timezone.localtime(a.start_time).isoformat(),
                            timezone.localtime(a.end_time).isoformat(), a.status, a.reason])
        elif kind == "diagnoses":
            w.writerow(["record_id", "patient_mrn", "patient_name", "doctor", "visit_date", "icd10_code", "icd10_description", "is_primary"])
            dx_qs = RecordDiagnosis.objects.select_related(
                "record__patient__user", "record__doctor__user", "icd10_code"
            ).order_by("-record__created_at", "-is_primary", "id")
            for d in dx_qs:
                rec = d.record
                pt = rec.patient
                w.writerow([
                    rec.id, pt.mrn, pt.user.get_full_name() or pt.user.username,
                    str(rec.doctor), timezone.localtime(rec.created_at).isoformat(),
                    d.icd10_code_id, d.icd10_code.description, "yes" if d.is_primary else "no",
                ])
        else:
            primary_dx = {}
            if RecordDiagnosis is not None:
                for d in RecordDiagnosis.objects.select_related("record", "icd10_code").order_by("record__patient_id", "-is_primary", "-record__created_at", "-id"):
                    pid = d.record.patient_id
                    if pid not in primary_dx:
                        primary_dx[pid] = f"{d.icd10_code_id} ({d.icd10_code.description})"
            w.writerow(["mrn", "gender", "date_of_birth", "cancer_type", "cancer_stage", "created_at", "primary_icd10"])
            for p in Patient.objects.order_by("id"):
                w.writerow([p.mrn, p.gender, p.date_of_birth, p.cancer_type, p.cancer_stage, p.created_at.date(), primary_dx.get(p.id, "")])
        return resp
