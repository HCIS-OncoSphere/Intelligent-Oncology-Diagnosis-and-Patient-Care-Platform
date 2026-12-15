"""Inbound HL7 v2 processor: handles QRY^A19 queries, ORU^R01 results, and ADT/SIU/ORM interoperability."""
import uuid

from django.db import transaction

from appointments.models import Appointment
from patients.models import Patient
from records.models import ClinicalOrder, OrderResult, RecordDiagnosis
from . import hl7_core as h
from .dispatch import patient_fields
from .models import Hl7Ack, Hl7Message


def _unique_control_id(raw_cid):
    cid = (raw_cid or "").strip()[:40] or f"IN-{uuid.uuid4().hex[:10]}"
    if Hl7Message.objects.filter(control_id=cid).exists():
        cid = f"{cid[:27]}-{uuid.uuid4().hex[:11]}"
    return cid


def _patient_clinical_snapshot(patient):
    pf = patient_fields(patient)
    pf["cancer_type"] = patient.cancer_type
    pf["cancer_stage"] = patient.cancer_stage

    diagnoses = [
        {"code": d.icd10_code_id, "description": d.icd10_code.description, "is_primary": d.is_primary}
        for d in RecordDiagnosis.objects.filter(record__patient=patient)
        .select_related("icd10_code")
        .order_by("-is_primary", "-id")[:10]
    ]
    appointments = [
        {
            "id": a.id,
            "start": a.start_time.strftime("%Y-%m-%d %H:%M"),
            "doctor": str(a.doctor),
            "status": a.status,
            "reason": a.reason,
        }
        for a in Appointment.objects.filter(patient=patient).select_related("doctor__user").order_by("-start_time")[:10]
    ]
    orders = []
    for o in ClinicalOrder.objects.filter(patient=patient).prefetch_related("results").order_by("-ordered_at")[:10]:
        latest_res = o.results.order_by("-reported_at").first()
        orders.append({
            "id": o.id,
            "order_type": o.order_type,
            "status": o.status,
            "description": o.description,
            "result_text": latest_res.result_text if latest_res else "",
        })
    return pf, diagnoses, appointments, orders


@transaction.atomic
def process_inbound_hl7(raw_message):
    """
    Validate, log, and execute an inbound HL7 v2 message against the EMR.
    Returns (ok, response_hl7_raw, hl7_message_obj, structured_data).
    """
    raw = (raw_message or "").replace("\r\n", "\r").replace("\n", "\r").strip()
    ok, err = h.validate(raw)
    if not ok:
        try:
            cid = _unique_control_id(h.control_id(raw))
        except Exception:
            cid = _unique_control_id("")
        msg = Hl7Message.objects.create(
            control_id=cid,
            message_type="ERR",
            trigger_event="ERR",
            direction="in",
            status="nacked",
            raw_message=raw or "(empty)",
        )
        ack_raw = h.build_ack(raw, False, err)
        Hl7Ack.objects.create(message=msg, ack_code="AE", error_text=err)
        return False, ack_raw, msg, {"error": err}

    parsed = h.parse_hl7(raw)
    mtype = parsed["message_type"]
    trigger = parsed["trigger_event"] or "000"
    cid = _unique_control_id(parsed["control_id"])

    # 1. QRY^A19: Patient & clinical record query
    if mtype == "QRY":
        mrn = (parsed["query_mrn"] or parsed["mrn"]).strip()
        patient = Patient.objects.select_related("user").filter(mrn__iexact=mrn).first() if mrn else None
        if patient is None:
            err_msg = f"Patient with MRN '{mrn}' not found."
            msg = Hl7Message.objects.create(
                control_id=cid, message_type=mtype, trigger_event=trigger,
                direction="in", status="nacked", raw_message=raw,
            )
            adr_raw = h.build_adr_a19(raw, patient=None, error=err_msg)
            Hl7Ack.objects.create(message=msg, ack_code="AE", error_text=err_msg)
            return False, adr_raw, msg, {"error": err_msg, "mrn": mrn}

        pf, diagnoses, appointments, orders = _patient_clinical_snapshot(patient)
        msg = Hl7Message.objects.create(
            control_id=cid, message_type=mtype, trigger_event=trigger,
            direction="in", status="acked", raw_message=raw, patient=patient,
        )
        adr_raw = h.build_adr_a19(raw, patient=pf, diagnoses=diagnoses, appointments=appointments, orders=orders)
        Hl7Ack.objects.create(message=msg, ack_code="AA")
        return True, adr_raw, msg, {
            "patient": pf,
            "diagnoses": diagnoses,
            "appointments": appointments,
            "orders": orders,
        }

    # Resolve patient if MRN is present
    mrn = parsed["mrn"].strip()
    patient = Patient.objects.select_related("user").filter(mrn__iexact=mrn).first() if mrn else None

    # 2. ORU^R01: Inbound diagnostic/lab result
    if mtype == "ORU":
        order = None
        oid_raw = parsed["order_id"].strip()
        if oid_raw.isdigit():
            qs = ClinicalOrder.objects.filter(pk=int(oid_raw))
            if patient is not None:
                qs = qs.filter(patient=patient)
            order = qs.first()
        if order is None:
            err_msg = f"Matching clinical order '{oid_raw}' not found for patient '{mrn or '?'}'."
            msg = Hl7Message.objects.create(
                control_id=cid, message_type=mtype, trigger_event=trigger,
                direction="in", status="nacked", raw_message=raw, patient=patient,
            )
            ack_raw = h.build_ack(raw, False, err_msg)
            Hl7Ack.objects.create(message=msg, ack_code="AE", error_text=err_msg)
            return False, ack_raw, msg, {"error": err_msg}

        result_text = (parsed["result_text"] or "").strip()
        if not result_text:
            err_msg = "OBX-5 result text is empty."
            msg = Hl7Message.objects.create(
                control_id=cid, message_type=mtype, trigger_event=trigger,
                direction="in", status="nacked", raw_message=raw, patient=order.patient, order=order,
            )
            ack_raw = h.build_ack(raw, False, err_msg)
            Hl7Ack.objects.create(message=msg, ack_code="AE", error_text=err_msg)
            return False, ack_raw, msg, {"error": err_msg}

        res = OrderResult(order=order, result_text=result_text)
        res._from_hl7_inbound = True
        res.save()
        order.status = ClinicalOrder.Status.COMPLETED
        order.save(update_fields=["status"])

        msg = Hl7Message.objects.create(
            control_id=cid, message_type=mtype, trigger_event=trigger,
            direction="in", status="acked", raw_message=raw,
            patient=order.patient, order=order, result=res,
        )
        ack_raw = h.build_ack(raw, True)
        Hl7Ack.objects.create(message=msg, ack_code="AA")
        return True, ack_raw, msg, {
            "order_id": order.id,
            "result_id": res.id,
            "result_text": res.result_text,
        }

    # 3. ADT / SIU / ORM inbound acknowledgement & patient/phone sync
    if mtype == "ADT" and trigger == "A08" and patient is not None and parsed["phone"]:
        if patient.phone != parsed["phone"]:
            patient.phone = parsed["phone"][:30]
            patient._from_hl7_inbound = True
            patient.save(update_fields=["phone"])

    msg = Hl7Message.objects.create(
        control_id=cid, message_type=mtype, trigger_event=trigger,
        direction="in", status="acked", raw_message=raw, patient=patient,
    )
    ack_raw = h.build_ack(raw, True)
    Hl7Ack.objects.create(message=msg, ack_code="AA")
    return True, ack_raw, msg, {"parsed": parsed}
