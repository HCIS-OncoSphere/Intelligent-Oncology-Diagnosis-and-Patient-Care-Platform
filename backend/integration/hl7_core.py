"""HL7 v2 helpers: build ADT/SIU/ORM/ORU, validate, build ACK/NACK, MLLP framing."""
import uuid
from datetime import datetime

import hl7

SB, EB, CR = b"\x0b", b"\x1c", b"\r"   # MLLP: <VT> message <FS><CR>


def _ts(dt=None):
    return (dt or datetime.now()).strftime("%Y%m%d%H%M%S")


def esc(v):
    """Escape HL7 delimiters and strip line breaks in free text."""
    s = str(v if v is not None else "")
    for a, b in (("\\", "\\E\\"), ("|", "\\F\\"), ("^", "\\S\\"), ("&", "\\T\\"), ("~", "\\R\\")):
        s = s.replace(a, b)
    return s.replace("\r", " ").replace("\n", " ")


def _msh(msg_type, trigger, sending="ONCOSPHERE", receiving="EMR"):
    return f"MSH|^~\\&|{sending}|HOSPITAL|{receiving}|HOSPITAL|{_ts()}||{msg_type}^{trigger}|{uuid.uuid4().hex[:12]}|P|2.5"


def _pid(p):
    return (f"PID|1||{esc(p['mrn'])}^^^ONCOSPHERE^MR||{esc(p.get('last', ''))}^{esc(p.get('first', ''))}"
            f"||{p.get('dob', '')}|{p.get('gender', '')}|||||{esc(p.get('phone', ''))}")


def build_adt(trigger, p):
    """ADT^A04 (register) / ADT^A08 (update). p: dict(mrn,last,first,dob 'YYYYMMDD',gender,phone)"""
    return "\r".join([_msh("ADT", trigger), f"EVN|{trigger}|{_ts()}", _pid(p)])


def build_siu(trigger, a):
    """SIU^S12 new / S14 modified / S15 cancelled. a: dict(id, mrn, start 'YYYYMMDDHHMM', minutes, doctor, reason, ...)"""
    return "\r".join([
        _msh("SIU", trigger),
        f"SCH|{a['id']}||||||{esc(a.get('reason', ''))}||{a['minutes']}|min|^^{a['minutes']}^{a['start']}",
        _pid(a),
        f"AIP|1||{esc(a['doctor'])}"])


def build_siu_s12(a):
    return build_siu("S12", a)


def build_orm(o):
    """ORM^O01 new order. o: patient fields + order_id, order_type"""
    return "\r".join([_msh("ORM", "O01"), _pid(o), f"ORC|NW|{o['order_id']}", f"OBR|1|{o['order_id']}||{esc(o['order_type'])}"])


def build_oru(r):
    """ORU^R01 result. r: patient fields + order_id, order_type, result_text"""
    return "\r".join([_msh("ORU", "R01"), _pid(r), f"OBR|1|{r['order_id']}||{esc(r['order_type'])}",
                      f"OBX|1|TX|{esc(r['order_type'])}||{esc(r['result_text'])}||||||F"])


REQUIRED = {
    "ADT": ["EVN", "PID"],
    "SIU": ["SCH", "PID"],
    "ORM": ["PID", "ORC"],
    "ORU": ["PID", "OBR", "OBX"],
    "QRY": ["QRD"],
    "ADR": ["MSA"],
}


def build_qry_a19(mrn, sending="EMR_CLIENT", receiving="ONCOSPHERE"):
    """QRY^A19 patient clinical query by MRN."""
    ts = _ts()
    return "\r".join([
        _msh("QRY", "A19", sending=sending, receiving=receiving),
        f"QRD|{ts}|R|I|{uuid.uuid4().hex[:8]}|||1^RD|{esc(mrn)}|DEM",
        f"QRF|ONCOSPHERE|{ts}",
    ])


def build_adr_a19(query_raw, patient=None, diagnoses=None, appointments=None, orders=None, error=""):
    """ADR^A19 response to QRY^A19 with demographics (PID) and clinical summary (OBX)."""
    try:
        control = control_id(query_raw)
    except Exception:
        control = "UNKNOWN"
    ok = patient is not None and not error
    code = "AA" if ok else "AE"
    segs = [
        _msh("ADR", "A19", sending="ONCOSPHERE", receiving="EMR_CLIENT"),
        f"MSA|{code}|{control}" + ("" if ok else f"|{esc(error)}"),
    ]
    if not ok:
        segs.append(f"ERR||||{esc(error or 'Patient not found')}")
        return "\r".join(segs)

    segs.append(f"QRD|{_ts()}|R|I|{control}|||1^RD|{esc(patient['mrn'])}|DEM")
    segs.append(_pid(patient))

    idx = 1
    cancer = " / ".join(x for x in (patient.get("cancer_type"), patient.get("cancer_stage")) if x)
    if cancer:
        segs.append(f"OBX|{idx}|TX|ONC-PROFILE^Oncology Profile^L||{esc(cancer)}||||||F")
        idx += 1
    for dx in diagnoses or []:
        code_str = esc(dx.get("code", ""))
        desc_str = esc(dx.get("description", ""))
        segs.append(f"OBX|{idx}|CE|ICD10^Diagnosis^L||{code_str}^{desc_str}^ICD10||||||F")
        idx += 1
    for ap in appointments or []:
        ap_txt = f"{ap.get('start', '')} | {ap.get('doctor', '')} | {ap.get('status', '')} | {ap.get('reason', '')}"
        segs.append(f"OBX|{idx}|TX|APPT^Appointment^L||{esc(ap_txt)}||||||F")
        idx += 1
    for ord_item in orders or []:
        ord_txt = f"#{ord_item.get('id', '')} {ord_item.get('order_type', '')} ({ord_item.get('status', '')}): {ord_item.get('result_text') or ord_item.get('description', '')}"
        segs.append(f"OBX|{idx}|TX|ORDER^Clinical Order^L||{esc(ord_txt)}||||||F")
        idx += 1
    return "\r".join(segs)


def _seg_field(seg, index, default=""):
    try:
        return str(seg[index])
    except Exception:
        return default


def parse_hl7(raw):
    """Parse raw HL7 v2 message into a structured dictionary for client/server interoperability."""
    m = hl7.parse(raw)
    msh = m.segment("MSH")
    mtype = str(msh[9][0][0]) if len(msh[9]) > 0 else ""
    trigger = str(msh[9][0][1]) if len(msh[9]) > 0 and len(msh[9][0]) > 1 else ""
    parsed = {
        "message_type": mtype,
        "trigger_event": trigger,
        "control_id": _seg_field(msh, 10),
        "sending_app": _seg_field(msh, 3),
        "receiving_app": _seg_field(msh, 5),
        "timestamp": _seg_field(msh, 7),
        "mrn": "",
        "patient_name": "",
        "phone": "",
        "order_id": "",
        "order_type": "",
        "result_text": "",
        "query_mrn": "",
        "ack_code": "",
        "ack_error": "",
        "observations": [],
        "segments": [str(s) for s in m],
    }
    for seg in m:
        name = str(seg[0])
        if name == "PID":
            try:
                parsed["mrn"] = str(seg[3][0][0])
            except Exception:
                parsed["mrn"] = _seg_field(seg, 3).split("^")[0]
            try:
                last = str(seg[5][0][0])
                first = str(seg[5][0][1]) if len(seg[5][0]) > 1 else ""
                parsed["patient_name"] = f"{first} {last}".strip()
            except Exception:
                parsed["patient_name"] = _seg_field(seg, 5)
            parsed["phone"] = _seg_field(seg, 13)
        elif name == "QRD":
            parsed["query_mrn"] = _seg_field(seg, 8).split("^")[0]
        elif name == "ORC":
            parsed["order_id"] = _seg_field(seg, 2)
        elif name == "OBR":
            if not parsed["order_id"]:
                parsed["order_id"] = _seg_field(seg, 2) or _seg_field(seg, 3)
            parsed["order_type"] = _seg_field(seg, 4)
        elif name == "OBX":
            obs_code = _seg_field(seg, 3)
            obs_val = _seg_field(seg, 5)
            parsed["observations"].append({"code": obs_code, "value": obs_val})
            if not parsed["result_text"]:
                parsed["result_text"] = obs_val
            else:
                parsed["result_text"] += f"; {obs_val}"
        elif name == "MSA":
            parsed["ack_code"] = _seg_field(seg, 1)
            parsed["ack_error"] = _seg_field(seg, 3)
    return parsed


def validate(raw):
    """Return (ok, error_text). Checks MSH fields, supported type and required segments."""
    try:
        m = hl7.parse(raw)
    except Exception as e:
        return False, f"Unparseable HL7: {e}"
    try:
        msh = m.segment("MSH")
        mtype = str(msh[9][0][0])
        control = str(msh[10])
    except Exception:
        return False, "Invalid MSH segment"
    if not control:
        return False, "Missing MSH-10 control id"
    if mtype not in REQUIRED:
        return False, f"Unsupported message type {mtype}"
    present = {str(s[0]) for s in m}
    missing = [s for s in REQUIRED[mtype] if s not in present]
    if missing:
        return False, f"Missing segments: {', '.join(missing)}"
    return True, ""


def control_id(raw):
    return str(hl7.parse(raw).segment("MSH")[10])


def build_ack(raw, ok, error=""):
    """AA on success, AE with ERR text on failure."""
    try:
        control = control_id(raw)
    except Exception:
        control = "UNKNOWN"
    code = "AA" if ok else "AE"
    segs = [f"MSH|^~\\&|EMR|HOSPITAL|ONCOSPHERE|HOSPITAL|{_ts()}||ACK|{uuid.uuid4().hex[:12]}|P|2.5",
            f"MSA|{code}|{control}" + ("" if ok else f"|{error}")]
    if not ok:
        segs.append(f"ERR||||{error}")
    return "\r".join(segs)


def frame(msg):
    return SB + msg.encode() + EB + CR


def unframe(data):
    return data.strip(SB + EB + CR).decode()

def build_oru_r01_for_report(report, review=None):
    """Build an HL7 v2.5 ORU^R01 message for an accepted or edited AIReport."""
    patient = report.patient
    p = {
        "mrn": getattr(patient, "mrn", "") or f"PAT-{patient.id}",
        "last": getattr(patient, "last_name", "") or "",
        "first": getattr(patient, "first_name", "") or "",
        "dob": patient.date_of_birth.strftime("%Y%m%d") if getattr(patient, "date_of_birth", None) else "",
        "gender": getattr(patient, "gender", "") or getattr(patient, "sex", "") or "",
        "phone": getattr(patient, "phone", "") or "",
    }
    status_code = "F" if getattr(report, "status", "") == "ACCEPTED" else "C"
    order_id = f"AI-{report.id}"

    segs = [
        _msh("ORU", "R01"),
        _pid(p),
        f"OBR|1|{order_id}||AI-CDSS^AI Oncology Report^L|||||||||||||||{status_code}",
    ]

    findings = list(report.findings.all())
    if findings:
        for idx, f in enumerate(findings, start=1):
            text = getattr(f, "edited_text", "") or getattr(f, "summary", "") or getattr(f, "label", "") or ""
            conf = float(getattr(f, "confidence", 0.0) or 0.0)
            segs.append(
                f"OBX|{idx}|TX|AI-FINDING-{idx}^Finding {idx}^L||{esc(f'{text} (conf={conf:.2f})')}||||||{status_code}"
            )
    else:
        impression = getattr(report, "impression", "") or "AI report reviewed"
        segs.append(f"OBX|1|TX|AI-IMPRESSION^Impression^L||{esc(impression)}||||||{status_code}")

    if review and getattr(review, "notes", ""):
        segs.append(f"NTE|1|L|{esc(review.notes)}")

    return "\r".join(segs)