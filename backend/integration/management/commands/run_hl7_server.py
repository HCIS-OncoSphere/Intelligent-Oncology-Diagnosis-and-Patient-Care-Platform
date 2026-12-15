"""Django management command to run an MLLP HL7 v2 server backed by the OncoSphere EMR database."""
import socketserver

from django.core.management.base import BaseCommand

from integration import hl7_core as h
from integration.inbound import process_inbound_hl7


class EmrMllpHandler(socketserver.BaseRequestHandler):
    def handle(self):
        buf = b""
        while h.EB not in buf:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            buf += chunk
        raw = h.unframe(buf)
        ok, resp_raw, msg_obj, _ = process_inbound_hl7(raw)
        print(
            f"[EMR HL7 IN] {msg_obj.message_type}^{msg_obj.trigger_event} "
            f"cid={msg_obj.control_id} -> {'AA' if ok else 'AE'}",
            flush=True,
        )
        self.request.sendall(h.frame(resp_raw))


class Command(BaseCommand):
    help = "Run the HL7 v2 MLLP TCP server connected directly to the OncoSphere EMR database."

    def add_arguments(self, parser):
        parser.add_argument("--host", default="0.0.0.0")
        parser.add_argument("--port", type=int, default=2575)

    def handle(self, *args, **options):
        host, port = options["host"], options["port"]
        with socketserver.ThreadingTCPServer((host, port), EmrMllpHandler) as srv:
            srv.allow_reuse_address = True
            self.stdout.write(self.style.SUCCESS(f"OncoSphere EMR HL7 MLLP server listening on {host}:{port}"))
            srv.serve_forever()
