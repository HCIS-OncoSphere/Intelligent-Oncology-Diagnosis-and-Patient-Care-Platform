"""HL7 v2 & EMR Client Application.

Interacts with:
1. The HL7 MLLP TCP server (send ADT/SIU/ORM/ORU and query patient records via QRY^A19 -> ADR^A19).
2. The OncoSphere EMR REST API (access patients, medical records/ICD-10 diagnoses, appointments, and clinical orders).

Examples:
  python client.py demo
  python client.py query-mrn MRN-1001
  python client.py --username dr.salma --password Doctor12345 patients
  python client.py --username dr.salma --password Doctor12345 records 1
  python client.py --username dr.salma --password Doctor12345 appointments
"""
import argparse
import json
import socket
import sys
import urllib.error
import urllib.request

import hl7
from hl7_core import (
    build_adt,
    build_orm,
    build_oru,
    build_qry_a19,
    build_siu_s12,
    frame,
    parse_hl7,
    unframe,
)


def send(msg, host="127.0.0.1", port=2575, timeout=5):
    """Send an HL7 v2 message over MLLP TCP and return (MSA-1 ack_code, raw_ack_or_adr)."""
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.sendall(frame(msg))
        data = b""
        while not data.endswith(b"\x1c\r"):
            chunk = s.recv(4096)
            if not chunk:
                break
            data += chunk
    raw_resp = unframe(data)
    ack = hl7.parse(raw_resp)
    return str(ack.segment("MSA")[1]), raw_resp


class EmrClient:
    """Client application for accessing OncoSphere EMR data and exchanging HL7 v2 messages."""

    def __init__(self, api_url="http://127.0.0.1:8000", hl7_host="127.0.0.1", hl7_port=2575, token=None):
        self.api_url = api_url.rstrip("/")
        self.hl7_host = hl7_host
        self.hl7_port = hl7_port
        self.token = token

    def login(self, username, password):
        resp = self._api("/api/auth/login/", method="POST", body={"username": username, "password": password}, auth=False)
        self.token = resp["access"]
        return self.token

    def _api(self, path, method="GET", body=None, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth and self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"{self.api_url}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"EMR API {method} {path} failed ({exc.code}): {detail}") from exc

    # --- EMR REST Access (Patients, Records, Appointments, Orders) ---
    def list_patients(self):
        return self._api("/api/patients/")

    def get_patient_chart(self, patient_id):
        return self._api(f"/api/records/chart/?patient={patient_id}")

    def list_appointments(self, patient_id=None):
        suffix = f"?patient={patient_id}" if patient_id else ""
        return self._api(f"/api/appointments/{suffix}")

    def list_orders(self, patient_id=None):
        suffix = f"?patient={patient_id}" if patient_id else ""
        return self._api(f"/api/orders/{suffix}")

    # --- HL7 MLLP Exchange ---
    def send_hl7(self, raw_msg):
        return send(raw_msg, host=self.hl7_host, port=self.hl7_port)

    def query_patient_hl7(self, mrn):
        qry = build_qry_a19(mrn)
        code, raw_adr = self.send_hl7(qry)
        return code, raw_adr, parse_hl7(raw_adr)

    def send_hl7_over_http(self, raw_msg):
        return self._api("/api/hl7/messages/receive/", method="POST", body={"raw_message": raw_msg})


def _run_demo(host, port):
    adt = build_adt("A04", dict(mrn="MRN-1001", last="Hassan", first="Omar", dob="19850402", gender="M", phone="01000000000"))
    siu = build_siu_s12(dict(id="77", mrn="MRN-1001", start="202611170900", minutes=30, doctor="EG-ONC-001", reason="Follow-up"))
    qry = build_qry_a19("MRN-1001")
    bad = adt.replace("PID", "XXX")  # PID segment missing -> expect NACK AE
    for name, m in [("ADT^A04", adt), ("SIU^S12", siu), ("QRY^A19", qry), ("INVALID ADT", bad)]:
        code, raw = send(m, host, port)
        print(f"{name:12} -> {code}")
        if name == "QRY^A19" and code == "AA":
            parsed = parse_hl7(raw)
            print(f"  Returned patient: {parsed['patient_name']} ({parsed['mrn']}), observations: {len(parsed['observations'])}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="OncoSphere EMR & HL7 v2 Client")
    parser.add_argument("--host", default="127.0.0.1", help="HL7 MLLP server host")
    parser.add_argument("--port", type=int, default=2575, help="HL7 MLLP server port")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="Django EMR base URL")
    parser.add_argument("--username", default="", help="EMR staff username")
    parser.add_argument("--password", default="", help="EMR staff password")

    sub = parser.add_subparsers(dest="cmd")
    sub.add_parser("demo", help="Send sample ADT^A04, SIU^S12, QRY^A19, and invalid ADT over MLLP")

    q_p = sub.add_parser("query-mrn", help="Query patient clinical record over HL7 QRY^A19")
    q_p.add_argument("mrn")

    sub.add_parser("patients", help="List EMR patients (requires --username/--password)")

    rec_p = sub.add_parser("records", help="Fetch patient chart (visits, ICD-10 diagnoses, plans, orders)")
    rec_p.add_argument("patient_id", type=int)

    appt_p = sub.add_parser("appointments", help="List EMR appointments")
    appt_p.add_argument("--patient", type=int, default=None)

    oru_p = sub.add_parser("send-oru", help="Send an inbound ORU^R01 result over MLLP")
    oru_p.add_argument("--mrn", required=True)
    oru_p.add_argument("--order-id", required=True)
    oru_p.add_argument("--order-type", default="lab")
    oru_p.add_argument("--result", required=True)

    args = parser.parse_args(argv)
    cmd = args.cmd or "demo"

    if cmd == "demo":
        _run_demo(args.host, args.port)
        return

    client = EmrClient(api_url=args.api_url, hl7_host=args.host, hl7_port=args.port)
    if args.username and args.password:
        client.login(args.username, args.password)

    if cmd == "query-mrn":
        code, raw, parsed = client.query_patient_hl7(args.mrn)
        print(f"ACK: {code}")
        print(raw.replace("\r", "\n"))
        if parsed["observations"]:
            print("\nClinical observations:")
            for obs in parsed["observations"]:
                print(f"  - {obs['code']}: {obs['value']}")
    elif cmd == "patients":
        rows = client.list_patients()
        for p in rows:
            print(f"#{p['id']} {p['mrn']} | {p.get('name', '')} | {p.get('cancer_type', '')} {p.get('cancer_stage', '')}")
    elif cmd == "records":
        chart = client.get_patient_chart(args.patient_id)
        print(f"Patient: {chart['name']} ({chart['mrn']})")
        print(f"Visits: {len(chart['visits'])}, Plans: {len(chart['plans'])}, Orders: {len(chart['orders'])}")
        for v in chart["visits"]:
            dx = ", ".join(f"{d['icd10_code']} ({d['description']})" for d in v.get("diagnoses", []))
            print(f"  Visit #{v['id']} | Dx: {dx or '—'} | Notes: {v.get('notes', '')[:80]}")
    elif cmd == "appointments":
        appts = client.list_appointments(args.patient)
        for a in appts:
            print(f"#{a['id']} {a['start_time']} | {a['status']} | {a.get('reason', '')}")
    elif cmd == "send-oru":
        raw_oru = build_oru({
            "mrn": args.mrn, "last": "", "first": "", "dob": "", "gender": "", "phone": "",
            "order_id": args.order_id, "order_type": args.order_type, "result_text": args.result,
        })
        code, resp = client.send_hl7(raw_oru)
        print(f"ORU^R01 -> {code}\n{resp.replace(chr(13), chr(10))}")


if __name__ == "__main__":
    main(sys.argv[1:])
