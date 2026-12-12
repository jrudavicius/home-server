"""Loopback-controlled API and BitTorrent tracker for the disposable Compose project."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
from urllib.parse import urlsplit


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, status=200, rotate=False):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        if rotate:
            self.send_header("Set-Cookie", "mam_id=fixture-rotated; Path=/")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/control":
            return self.send_error(404)
        changes = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with self.server.lock:
            self.server.settings.update(changes)
        self.reply(b"ok")

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/dynamic":
            fault = self.server.settings.get("fault")
            if fault == "timeout":
                time.sleep(11)
                self.close_connection = True
                return
            if fault == "unreachable":
                self.close_connection = True
                return
            if fault == "malformed":
                return self.reply(b"{")
            if fault and isinstance(fault, list):
                status, success, msg = fault
                return self.reply(json.dumps(dict(Success=success, msg=msg, ip="192.0.2.2",
                                                  ASN=64500, AS="Fixture")).encode(), status)

        server = self.server
        with server.lock:
            cfg = server.settings.copy()
            if path == "/evidence":
                return self.reply(json.dumps(server.events).encode())
            if path == "/dynamic":
                now = time.time() + cfg["advance"]
                cookie = self.headers.get("Cookie")
                rotated = cookie == "mam_id=fixture-rotated"
                valid = rotated or (not server.events and cookie == "mam_id=fixture-seed")
                status, msg = 200, "No change"
                if not valid:
                    status, msg = 403, "Invalid Session - Invalid Cookie"
                elif cfg["false200"]:
                    msg = "Not applied"
                elif cfg["exit"] != server.address:
                    if now - server.changed < 3600:
                        status, msg = 429, "Last change too recent"
                    else:
                        server.address, server.changed = cfg["exit"], now
                        msg = "Completed"
                ok = status == 200 and not cfg["false200"]
                server.events.append(dict(kind="contact", at=time.time(), source=self.client_address[0],
                                          status=status, success=ok, rotated=rotated))
                return self.reply(json.dumps(dict(Success=ok, ip=cfg["exit"], AS="Fixture", ASN=64500,
                                                  msg=msg)).encode(), status, valid and not rotated)
            if not path.endswith("/announce"):
                return self.send_error(404)
            name = path.split("/")[1]
            mode = cfg.get(name, "success")
            server.events.append(dict(kind=name, at=time.time(), source=self.client_address[0], mode=mode))
        if mode == "timeout":
            time.sleep(50)  # Transmission 4.1.4 times out at 45s with no HTTP reply.
            self.close_connection = True
            return
        if mode in ("failure", "warm"):
            interval = 600 if mode == "failure" else 3
            self.reply(f"d14:failure reason12:fixture wait8:intervali{interval}e12:min intervali2ee".encode())
        else:
            interval = 3 if mode == "short" else 600
            self.reply(f"d8:intervali{interval}e12:min intervali1e5:peers0:e".encode())


server = ThreadingHTTPServer(("0.0.0.0", 8081), Fixture)
server.lock = threading.Lock()
server.settings = {"exit": "192.0.2.1", "advance": 0, "false200": False}
server.events = []
server.address, server.changed = "", 0
server.serve_forever()
