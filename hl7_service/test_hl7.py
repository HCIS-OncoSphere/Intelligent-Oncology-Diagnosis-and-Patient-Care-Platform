import threading, time, socketserver, unittest
import hl7_core as h, client, server


class T(unittest.TestCase):
    P = dict(mrn="M1", last="A", first="B", dob="19900101", gender="F")

    def test_adt_valid(self):
        self.assertEqual(h.validate(h.build_adt("A04", self.P)), (True, ""))

    def test_siu_valid(self):
        m = h.build_siu_s12(dict(id="1", mrn="M1", start="202611170900", minutes=30, doctor="D"))
        self.assertTrue(h.validate(m)[0])

    def test_missing_segment_nack(self):
        ok, err = h.validate(h.build_adt("A04", self.P).replace("PID", "ZZZ"))
        self.assertFalse(ok); self.assertIn("PID", err)
        self.assertIn("MSA|AE", h.build_ack(h.build_adt("A04", self.P), ok, err))

    def test_garbage(self):
        self.assertFalse(h.validate("not hl7")[0])

    def test_qry_and_adr_a19(self):
        qry = h.build_qry_a19("M1")
        self.assertEqual(h.validate(qry), (True, ""))
        adr = h.build_adr_a19(
            qry,
            patient={**self.P, "cancer_type": "Pancreatic", "cancer_stage": "II"},
            diagnoses=[{"code": "C25.9", "description": "Pancreas"}],
            appointments=[{"start": "2026-12-16 10:00", "doctor": "Dr. Salma", "status": "scheduled", "reason": "Follow-up"}],
            orders=[{"id": 5, "order_type": "lab", "status": "completed", "result_text": "WBC 6.1"}],
        )
        self.assertEqual(h.validate(adr), (True, ""))
        parsed = h.parse_hl7(adr)
        self.assertEqual(parsed["message_type"], "ADR")
        self.assertEqual(parsed["mrn"], "M1")
        self.assertEqual(parsed["ack_code"], "AA")
        self.assertGreaterEqual(len(parsed["observations"]), 3)

        err_adr = h.build_adr_a19(qry, patient=None, error="Missing")
        self.assertEqual(h.parse_hl7(err_adr)["ack_code"], "AE")

    def test_parse_hl7_oru(self):
        oru = h.build_oru({**self.P, "order_id": "12", "order_type": "lab", "result_text": "Hb 13.5"})
        parsed = h.parse_hl7(oru)
        self.assertEqual(parsed["mrn"], "M1")
        self.assertEqual(parsed["order_id"], "12")
        self.assertEqual(parsed["result_text"], "Hb 13.5")

    def test_end_to_end_over_socket(self):
        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), server.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.assertEqual(client.send(h.build_adt("A04", self.P), port=port)[0], "AA")
        self.assertEqual(client.send(h.build_adt("A04", self.P).replace("EVN", "QQQ"), port=port)[0], "AE")
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
