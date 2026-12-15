"""HL7 v2 MLLP receiver (acts as EMR or bridges MLLP <-> OncoSphere REST API).

Standalone usage:
  python server.py [port]

EMR-backed bridge usage (queries/updates Django EMR via REST API):
  python server.py --port 2575 --api-url http://127.0.0.1:8000 --username dr.salma --password Doctor12345
"""
import argparse
import json
import socketserver
import sys
import urllib.error
import urllib.request

from hl7_core import build_ack, frame, unframe, validate, EB


def _login_api(api_url, username, password):
    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/api/auth/login/",
        data=json.dumps({"username": username, "password": password}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))["access"]


def _forward_to_emr(raw, api_url, token):
    req = urllib.request.Request(
        f"{api_url.rstrip('/')}/api/hl7/messages/receive/",
        data=json.dumps({"raw_message": raw}).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            return payload.get("ok", True), payload.get("ack_message", "")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(body)
            if payload.get("ack_message"):
                return False, payload["ack_message"]
        except Exception:
            pass
        return False, build_ack(raw, False, f"EMR HTTP {exc.code}")


class Handler(socketserver.BaseRequestHandler):
    api_url = None
    api_token = None

    def handle(self):
        buf = b""
        while EB not in buf:
            chunk = self.request.recv(4096)
            if not chunk:
                return
            buf += chunk
        raw = unframe(buf)

        if self.api_url and self.api_token:
            ok, ack = _forward_to_emr(raw, self.api_url, self.api_token)
        else:
            ok, err = validate(raw)
            ack = build_ack(raw, ok, err)

        first_line = raw.splitlines()[0][:60] if raw else ""
        print(f"[HL7 IN ] {first_line}...  -> {'ACK/ADR AA' if ok else 'NACK AE'}", flush=True)
        self.request.sendall(frame(ack))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OncoSphere HL7 v2 MLLP Server")
    parser.add_argument("legacy_port", nargs="?", type=int, help="Optional positional port (default 2575)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--api-url", default="", help="Optional Django EMR API URL (e.g. http://127.0.0.1:8000)")
    parser.add_argument("--token", default="", help="Optional JWT access token for EMR API")
    parser.add_argument("--username", default="", help="EMR staff username for login when --api-url is set")
    parser.add_argument("--password", default="", help="EMR staff password for login when --api-url is set")
    args = parser.parse_args()

    port = args.port or args.legacy_port or 2575
    token = args.token
    if args.api_url and not token and args.username and args.password:
        token = _login_api(args.api_url, args.username, args.password)

    Handler.api_url = args.api_url or None
    Handler.api_token = token or None

    with socketserver.ThreadingTCPServer((args.host, port), Handler) as s:
        s.allow_reuse_address = True
        mode = f"EMR-backed ({args.api_url})" if Handler.api_url else "standalone validator"
        print(f"HL7 server listening on {args.host}:{port} [{mode}]", flush=True)
        s.serve_forever()
