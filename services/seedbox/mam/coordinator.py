"""Private read-only status and the bounded cached-state poller."""

import base64
from datetime import datetime, timezone
from html import escape
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time

from authorization import Verdict, timestamp, verdict
from daemon import RPC_DIR
from recovery import AMBIGUOUS, FAILED, ISSUED, NATIVE, PENDING, SUCCEEDED, RPC, Recovery


PHASE_LABELS = {
    NATIVE: "Waiting for Transmission",
    AMBIGUOUS: "Waiting for a newer tracker result",
    PENDING: "Waiting for permitted reannounce",
    ISSUED: "Awaiting tracker result",
    SUCCEEDED: "Subsequent tracker announce succeeded",
    FAILED: "Subsequent tracker announce failed",
}


def phase_label(phase):
    return PHASE_LABELS.get(phase, "Unknown recovery phase")


def secret(name):
    value = Path("/run/secrets", name).read_text().rstrip("\r\n")
    if not value:
        raise ValueError(f"Empty {name} file")
    return value


class Monitor:
    def __init__(self, token):
        self.token = token
        self.state = {}
        self.available = False
        self.started = time.time()
        self.last_contact = 0
        self.progress = "Waiting for Mousehole."
        self.counts = {}
        self.latest = None

    def read(self):
        conn = http.client.HTTPConnection("mousehole", 5010, timeout=5)
        try:
            conn.request("GET", "/state", headers={"Authorization": "Bearer " + self.token})
            reply = conn.getresponse()
            if reply.status != 200:
                raise ValueError
            state = json.loads(reply.read(64 * 1024))
            if not isinstance(state, dict):
                raise ValueError
            self.state, self.available = state, True
            self.last_contact = max(self.last_contact, verdict(state, time.time()).at)
        except (ValueError, OSError, http.client.HTTPException):
            self.available = False
        finally:
            conn.close()
        return self.current()

    def current(self):
        result = verdict(self.state, time.time())
        if not self.available:
            return Verdict(action="Check Mousehole availability and its private API credential.", at=result.at)
        if result.at and result.at < self.last_contact:
            return Verdict(action="Check Mousehole contact timestamps and the system clock.", at=result.at)
        if result.accepted and result.at <= self.started:
            return Verdict(action="Wait for a new contact after coordinator startup.", at=result.at)
        return result

    def page(self):
        v = self.current()
        age = f"{max(0, int(time.time() - v.at))} seconds ago" if v.at else "Unknown"
        next_at = timestamp(self.state.get("nextContactAt"))
        scheduled = datetime.fromtimestamp(next_at, timezone.utc).strftime("%H:%M:%S UTC") if next_at else "Awaiting schedule"
        counts = "".join(f"<li>{escape(phase_label(phase))} ({count})</li>"
                         for phase, count in sorted(self.counts.items()))
        latest = ""
        if self.latest:
            key, when, phase = self.latest
            when = datetime.fromtimestamp(when, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            latest = f"<p>{escape(phase_label(phase))} for <code>{escape(key[:12])}</code> at {when}.</p>"
        return f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>MaM authorization</title>
<main><a href="https://homewherever.duckdns.org/">Home Server</a><h1>MaM authorization</h1><h2>{escape(v.title)}</h2>
<dl><dt>Last contact</dt><dd>{age}</dd><dt>Next scheduled contact</dt><dd>{scheduled}</dd>
<dt>Reported exit</dt><dd>{escape(v.ip or "Unknown")}</dd><dt>Next action</dt><dd>{escape(v.action)}</dd></dl>
<h2>Tracker announcements</h2><p>{escape(self.progress)}</p>{latest}<ul>{counts}</ul>
<a href="https://mousehole.homewherever.duckdns.org/web/">Manage Mousehole cookie</a></main></html>""".encode()


def owner_authorization():
    user = (RPC_DIR / "owner-username").read_text()
    if not user:
        raise ValueError("Missing owner username")
    password = secret("torrent_client_user_password")
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def serve(monitor):
    class Status(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path != "/mam/":
                self.send_error(404)
                return
            supplied = self.headers.get("Authorization", "").encode()
            try:
                authorization = owner_authorization()
            except (OSError, ValueError):
                self.send_error(503)
                return
            if not hmac.compare_digest(supplied, authorization.encode()):
                self.send_response(401)
                self.send_header("WWW-Authenticate", 'Basic realm="Seedbox"')
                self.end_headers()
                return
            page = monitor.page()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.send_header("Content-Length", str(len(page)))
            self.end_headers()
            self.wfile.write(page)

    return ThreadingHTTPServer(("0.0.0.0", 8080), Status)


def log_status(monitor):
    # Only the locally defined verdict and repair guidance go into logs.
    current = monitor.current()
    counts = sorted((phase_label(phase), count) for phase, count in monitor.counts.items())
    return current.title, current.action, monitor.progress, counts


def main(interval=30):
    os.umask(0o077)
    monitor = Monitor(secret("mousehole_token"))
    recovery = Recovery("/var/lib/mam-recovery/state.sqlite", RPC(owner_authorization),
                        monitor.read, "/run/secrets/mam_tracker_policy")
    monitor.started = recovery.started
    monitor.last_contact = recovery.auth()["contact"]
    service = serve(monitor)
    threading.Thread(target=service.serve_forever, daemon=True).start()
    last = None
    while True:
        try:
            monitor.progress = recovery.poll()
            monitor.counts = recovery.summary()
            monitor.latest = recovery.latest_result()
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            monitor.progress = "Check the tracker policy, private RPC access and coordinator state. Transmission keeps its schedule."
        status = log_status(monitor)
        if status != last:
            print(*status, flush=True)
            last = status
        time.sleep(interval)


if __name__ == "__main__":
    main()
