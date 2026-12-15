from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from accounts.permissions import IsStaffRole
from appointments.models import Appointment
from patients.models import Patient
from records.models import ClinicalOrder
from . import hl7_core as h
from .dispatch import dispatch, patient_fields, transmit
from .inbound import process_inbound_hl7
from .models import Hl7Message


class Hl7Serializer(serializers.ModelSerializer):
    acks = serializers.SerializerMethodField()
    patient_mrn = serializers.CharField(source="patient.mrn", read_only=True, default="")

    class Meta:
        model = Hl7Message
        fields = [
            "id", "control_id", "message_type", "trigger_event", "direction", "status",
            "raw_message", "patient", "patient_mrn", "appointment", "order", "result",
            "created_at", "acks",
        ]

    def get_acks(self, m):
        return [{"ack_code": a.ack_code, "error_text": a.error_text} for a in m.acks.all()]


class Hl7MessageViewSet(viewsets.ReadOnlyModelViewSet):
    """HL7 message log & interoperability endpoints (F10)."""
    serializer_class = Hl7Serializer
    permission_classes = [IsStaffRole]

    def get_queryset(self):
        qs = Hl7Message.objects.select_related("patient").prefetch_related("acks").order_by("-id")
        params = self.request.query_params
        if d := params.get("direction"):
            qs = qs.filter(direction=d)
        if mt := params.get("message_type"):
            qs = qs.filter(message_type=mt.upper())
        if st := params.get("status"):
            qs = qs.filter(status=st)
        if pid := params.get("patient"):
            if pid.isdigit():
                qs = qs.filter(patient_id=int(pid))
        return qs

    @action(detail=True, methods=["post"])
    def resend(self, request, pk=None):
        msg = self.get_object()
        if msg.status not in ("queued", "failed"):
            return Response({"detail": "Only queued or failed messages can be resent."}, status=409)
        return Response(Hl7Serializer(transmit(msg)).data)

    @action(detail=False, methods=["post"])
    def receive(self, request):
        """Receive an inbound HL7 v2 message (ADT, SIU, ORM, ORU, QRY^A19) and return ACK or ADR^A19."""
        raw = request.data.get("raw_message")
        if not raw or not str(raw).strip():
            return Response({"raw_message": ["This field is required."]}, status=400)
        ok, ack_raw, msg_obj, data = process_inbound_hl7(str(raw))
        return Response(
            {
                "ok": ok,
                "ack_code": "AA" if ok else "AE",
                "ack_message": ack_raw,
                "message": Hl7Serializer(msg_obj).data,
                "data": data,
            },
            status=200 if ok else 422,
        )

    @action(detail=False, methods=["post"])
    def sync(self, request):
        """Build & dispatch an HL7 message for a patient (ADT), appointment (SIU), order (ORM), or MRN query (QRY)."""
        kind = (request.data.get("kind") or "").lower()
        if kind == "patient":
            patient = get_object_or_404(Patient.objects.select_related("user"), pk=request.data.get("patient"))
            raw = h.build_adt("A08", patient_fields(patient))
            msg = dispatch(raw, "ADT", "A08", patient=patient)
            return Response({"message": Hl7Serializer(msg).data}, status=201)

        if kind == "appointment":
            appt = get_object_or_404(
                Appointment.objects.select_related("patient__user", "doctor__user"),
                pk=request.data.get("appointment"),
            )
            trig = "S15" if appt.status == Appointment.Status.CANCELLED else "S14"
            d = patient_fields(appt.patient)
            d.update(
                id=appt.id,
                start=appt.start_time.strftime("%Y%m%d%H%M"),
                minutes=int((appt.end_time - appt.start_time).total_seconds() // 60),
                doctor=appt.doctor.license_no,
                reason=appt.reason,
            )
            msg = dispatch(h.build_siu(trig, d), "SIU", trig, patient=appt.patient, appointment=appt)
            return Response({"message": Hl7Serializer(msg).data}, status=201)

        if kind == "order":
            order = get_object_or_404(ClinicalOrder.objects.select_related("patient__user"), pk=request.data.get("order"))
            d = patient_fields(order.patient)
            d.update(order_id=order.id, order_type=order.order_type)
            msg = dispatch(h.build_orm(d), "ORM", "O01", patient=order.patient, order=order)
            return Response({"message": Hl7Serializer(msg).data}, status=201)

        if kind == "query":
            mrn = (request.data.get("mrn") or "").strip()
            if not mrn:
                return Response({"mrn": ["This field is required."]}, status=400)
            raw_qry = h.build_qry_a19(mrn)
            ok, adr_raw, msg_obj, data = process_inbound_hl7(raw_qry)
            return Response(
                {
                    "ok": ok,
                    "ack_code": "AA" if ok else "AE",
                    "query_message": raw_qry,
                    "ack_message": adr_raw,
                    "message": Hl7Serializer(msg_obj).data,
                    "data": data,
                },
                status=200 if ok else 404,
            )

        return Response({"kind": ["Use one of: patient, appointment, order, query."]}, status=400)
