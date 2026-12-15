import socketserver, threading
from datetime import timedelta
from types import SimpleNamespace
from django.apps import apps
from django.test import override_settings
from django.utils import timezone

from accounts.testing import BaseCase
from integration import hl7_core as h
from integration.dispatch import dispatch_ai_report_oru
from integration.models import Hl7Message


class EMR(socketserver.BaseRequestHandler):
    """Tiny fake EMR for tests: validates and ACKs."""
    def handle(self):
        buf = b""
        while h.EB not in buf:
            buf += self.request.recv(4096)
        raw = h.unframe(buf)
        ok, err = h.validate(raw)
        self.request.sendall(h.frame(h.build_ack(raw, ok, err)))


class Hl7Tests(BaseCase):
    def test_patient_registration_logs_adt_a04(self):
        r = self.c.post("/api/auth/register/", dict(username="new", password="Secret1234", email="n@x.com", first_name="N", last_name="M", date_of_birth="2000-01-01", gender="F"), format="json")
        self.assertEqual(r.status_code, 201)
        m = Hl7Message.objects.filter(message_type="ADT", trigger_event="A04").latest("id")
        self.assertEqual(m.status, "queued")          # HL7_ENABLED is off by default
        self.assertTrue(h.validate(m.raw_message)[0])

    def test_loaddata_does_not_send_new_messages(self):
        # Restoring a database copy (dumpdata -> loaddata) must not create duplicate HL7 messages.
        import json, os, tempfile
        from django.core import serializers
        from django.core.management import call_command
        data = serializers.serialize("json", type(self.pt1).objects.filter(pk=self.pt1.pk))
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            f.write(data)
        try:
            before = Hl7Message.objects.count()
            call_command("loaddata", f.name, verbosity=0)
            self.assertEqual(Hl7Message.objects.count(), before)
        finally:
            os.remove(f.name)

    def test_profile_update_logs_adt_a08(self):
        self.as_p1()
        self.c.patch(f"/api/patients/{self.pt1.id}/", dict(address="Cairo"), format="json")
        self.assertTrue(Hl7Message.objects.filter(trigger_event="A08", patient=self.pt1).exists())

    def test_appointment_siu_and_cancel(self):
        self.as_p1()
        s = timezone.now() + timedelta(days=2)
        a = self.c.post("/api/appointments/", dict(doctor=self.doctor.id, start_time=s.isoformat(), end_time=(s + timedelta(minutes=30)).isoformat()), format="json")
        self.assertEqual(a.status_code, 201)
        self.assertTrue(Hl7Message.objects.filter(trigger_event="S12").exists())
        self.c.post(f"/api/appointments/{a.data['id']}/cancel/")
        self.assertTrue(Hl7Message.objects.filter(trigger_event="S15").exists())

    def test_order_orm_and_result_oru(self):
        self.as_doctor()
        o = self.c.post("/api/orders/", dict(patient=self.pt1.id, order_type="lab", description="CBC"), format="json")
        self.assertTrue(Hl7Message.objects.filter(message_type="ORM").exists())
        self.c.post(f"/api/orders/{o.data['id']}/result/", dict(result_text="WBC 6.1 | normal"), format="json")
        oru = Hl7Message.objects.get(message_type="ORU")
        self.assertTrue(h.validate(oru.raw_message)[0])      # '|' in the text was escaped, message still valid

    def test_send_to_emr_acked(self):
        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), EMR)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        with override_settings(HL7_ENABLED=True, HL7_HOST="127.0.0.1", HL7_PORT=srv.server_address[1]):
            self.as_doctor()
            self.c.post("/api/orders/", dict(patient=self.pt1.id, order_type="imaging"), format="json")
        srv.shutdown(); srv.server_close()
        m = Hl7Message.objects.filter(message_type="ORM").latest("id")
        self.assertEqual(m.status, "acked")
        self.assertEqual(m.acks.first().ack_code, "AA")

    def test_emr_down_marks_failed_but_api_still_works(self):
        with override_settings(HL7_ENABLED=True, HL7_HOST="127.0.0.1", HL7_PORT=1):
            self.as_doctor()
            r = self.c.post("/api/orders/", dict(patient=self.pt1.id, order_type="lab"), format="json")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(Hl7Message.objects.filter(message_type="ORM").latest("id").status, "failed")

    def test_log_visibility(self):
        self.as_p1()
        self.assertEqual(self.c.get("/api/hl7/messages/").status_code, 403)
        self.as_doctor()
        self.assertEqual(self.c.get("/api/hl7/messages/").status_code, 200)

    def test_ai_report_dispatches_oru_r01(self):
        findings = [
            SimpleNamespace(
                label="Pulmonary nodule",
                summary="12mm RUL nodule",
                edited_text="Benign granuloma 12mm",
                confidence=0.91,
            )
        ]
        report = SimpleNamespace(
            id=42,
            study=SimpleNamespace(patient=self.pt1),
            status="edited",
            summary="Single nodule",
            findings=SimpleNamespace(all=lambda: findings),
        )
        review = SimpleNamespace(comment="Confirmed benign | no follow-up")

        msg = dispatch_ai_report_oru(report, review=review)
        self.assertIsNotNone(msg)
        self.assertEqual(msg.message_type, "ORU")
        self.assertEqual(msg.trigger_event, "R01")
        self.assertEqual(msg.patient, self.pt1)
        self.assertTrue(h.validate(msg.raw_message)[0])
        self.assertIn(self.pt1.mrn, msg.raw_message)
        self.assertIn("Benign granuloma 12mm", msg.raw_message)

    def test_appointment_reschedule_logs_siu_s14(self):
        from datetime import time
        from appointments.models import DoctorAvailability
        for d in range(7):
            DoctorAvailability.objects.create(doctor=self.doctor, day_of_week=d, start_time=time(8), end_time=time(18))
        self.as_p1()
        s = (timezone.localtime() + timedelta(days=2)).replace(hour=10, minute=0, second=0, microsecond=0)
        a = self.c.post("/api/appointments/", dict(doctor=self.doctor.id, start_time=s.isoformat(), end_time=(s + timedelta(minutes=30)).isoformat()), format="json")
        self.assertEqual(a.status_code, 201)
        s2 = s + timedelta(days=1)
        res = self.c.post(f"/api/appointments/{a.data['id']}/reschedule/", dict(start_time=s2.isoformat(), end_time=(s2 + timedelta(minutes=30)).isoformat()), format="json")
        self.assertEqual(res.status_code, 200)
        self.assertTrue(Hl7Message.objects.filter(message_type="SIU", trigger_event="S14", appointment_id=a.data["id"]).exists())

    def test_inbound_qry_a19_and_oru_r01_and_sync(self):
        from records.models import ClinicalOrder, MedicalRecord, RecordDiagnosis
        rec = MedicalRecord.objects.create(patient=self.pt1, doctor=self.doctor, notes="Follow up")
        RecordDiagnosis.objects.create(record=rec, icd10_code_id="C25.9", is_primary=True)
        order = ClinicalOrder.objects.create(patient=self.pt1, doctor=self.doctor, order_type="lab", description="CBC")

        self.as_doctor()
        # 1. Inbound QRY^A19 returns ADR^A19 with patient ICD-10 diagnosis and order
        qry = h.build_qry_a19(self.pt1.mrn)
        r_qry = self.c.post("/api/hl7/messages/receive/", {"raw_message": qry}, format="json")
        self.assertEqual(r_qry.status_code, 200)
        self.assertTrue(r_qry.data["ok"])
        self.assertEqual(r_qry.data["ack_code"], "AA")
        self.assertIn("C25.9", r_qry.data["ack_message"])
        self.assertEqual(r_qry.data["message"]["direction"], "in")
        self.assertEqual(r_qry.data["data"]["diagnoses"][0]["code"], "C25.9")

        # 2. Inbound ORU^R01 completes the clinical order without echoing an outbound ORU
        before_out_oru = Hl7Message.objects.filter(direction="out", message_type="ORU").count()
        oru = h.build_oru({
            "mrn": self.pt1.mrn, "last": "A", "first": "B", "dob": "19900101", "gender": "F", "phone": "",
            "order_id": str(order.id), "order_type": "lab", "result_text": "WBC 6.4 normal",
        })
        r_oru = self.c.post("/api/hl7/messages/receive/", {"raw_message": oru}, format="json")
        self.assertEqual(r_oru.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, ClinicalOrder.Status.COMPLETED)
        self.assertEqual(order.results.first().result_text, "WBC 6.4 normal")
        self.assertEqual(Hl7Message.objects.filter(direction="out", message_type="ORU").count(), before_out_oru)

        # 3. Invalid inbound HL7 returns 422 + NACK AE
        r_bad = self.c.post("/api/hl7/messages/receive/", {"raw_message": "not hl7"}, format="json")
        self.assertEqual(r_bad.status_code, 422)
        self.assertEqual(r_bad.data["ack_code"], "AE")

        # 4. Sync endpoint for patient, order, and query
        r_sync_pt = self.c.post("/api/hl7/messages/sync/", {"kind": "patient", "patient": self.pt1.id}, format="json")
        self.assertEqual(r_sync_pt.status_code, 201)
        self.assertEqual(r_sync_pt.data["message"]["trigger_event"], "A08")

        r_sync_ord = self.c.post("/api/hl7/messages/sync/", {"kind": "order", "order": order.id}, format="json")
        self.assertEqual(r_sync_ord.status_code, 201)
        self.assertEqual(r_sync_ord.data["message"]["message_type"], "ORM")

        r_sync_q = self.c.post("/api/hl7/messages/sync/", {"kind": "query", "mrn": self.pt1.mrn}, format="json")
        self.assertEqual(r_sync_q.status_code, 200)
        self.assertEqual(r_sync_q.data["ack_code"], "AA")