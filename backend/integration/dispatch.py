"""Build, log and (if HL7_ENABLED) send an HL7 message to the EMR. Never raises: HL7 problems must not break the API."""
import logging
import socket

from django.conf import settings

from . import hl7_core as h
from .models import Hl7Ack, Hl7Message

log = logging.getLogger(__name__)


def patient_fields(p):
    u = p.user
    return dict(mrn=p.mrn, last=u.last_name or u.username, first=u.first_name, dob=str(p.date_of_birth).replace("-", "")[:8],
                gender=p.gender, phone=p.phone)


def transmit(msg):
    """Send a logged message over MLLP and record the ACK/NACK."""
    try:
        with socket.create_connection((settings.HL7_HOST, settings.HL7_PORT), timeout=3) as s:
            s.sendall(h.frame(msg.raw_message))
            data = b""
            while h.EB not in data:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
        import hl7
        ack = hl7.parse(h.unframe(data))
        code = str(ack.segment("MSA")[1])
        err = str(ack.segment("MSA")[3]) if code != "AA" else ""
        Hl7Ack.objects.create(message=msg, ack_code=code, error_text=err)
        msg.status = "acked" if code == "AA" else "nacked"
    except Exception as e:  # network down, bad ACK ...
        log.warning("HL7 send failed: %s", e)
        msg.status = "failed"
    msg.save(update_fields=["status"])
    return msg


def dispatch(raw, mtype, trigger, **links):
    ok, err = h.validate(raw)
    if not ok:
        log.error("Refusing to log invalid outbound HL7: %s", err)
        return None
    msg = Hl7Message.objects.create(control_id=h.control_id(raw), message_type=mtype, trigger_event=trigger,
                                    raw_message=raw, **links)
    if settings.HL7_ENABLED:
        transmit(msg)
    return msg

def dispatch_ai_report_oru(report, review=None):
    """Build, validate, log, and send an ORU^R01 message for an accepted or edited AIReport."""
    patient = report.study.patient if hasattr(report, "study") and report.study is not None else report.patient
    p = patient_fields(patient)
    status_code = "F" if str(getattr(report, "status", "")).upper() == "ACCEPTED" else "C"
    order_id = f"AI-{report.id}"

    findings = list(report.findings.all())
    if findings:
        lines = []
        for idx, f in enumerate(findings, start=1):
            text = getattr(f, "edited_text", "") or getattr(f, "summary", "") or getattr(f, "label", "") or ""
            conf = float(getattr(f, "confidence", 0.0) or 0.0)
            lines.append(f"[{idx}] {text} (conf={conf:.2f})")
        result_text = "; ".join(lines)
    else:
        result_text = getattr(report, "summary", "") or getattr(report, "impression", "") or "AI report reviewed"

    note = getattr(review, "comment", "") or getattr(review, "notes", "") if review else ""
    if note:
        result_text = f"{result_text} | Note: {note}"

    raw = h.build_oru({
        **p,
        "order_id": order_id,
        "order_type": f"AI-CDSS^{status_code}",
        "result_text": result_text,
    })
    return dispatch(raw, "ORU", "R01", patient=patient)