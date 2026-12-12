"""Serve Transmission's original HTTP interface, ordering writers with recovery."""

from contextlib import nullcontext
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import socket
from socketserver import ThreadingUnixStreamServer
import threading
from urllib.parse import urlsplit

from daemon import RPC_DIR, UNCERTAIN_WRITER


ORDER = threading.Lock()
UPSTREAM_TIMEOUT = 30  # Includes Transmission's 20-second port test.


def expire(sock):
    # A per-read socket timeout alone allows a trickle of bytes indefinitely.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass  # The response may already have closed this connection.


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Ambiguous RPC")
    return fields

# Headers emitted by Transmission 4.1.4, including RPC version negotiation for the CLI.
RESPONSE_HEADERS = ("Allow", "Cache-Control", "Content-Encoding", "Content-Security-Policy",
                    "Content-Type", "Expires", "Last-Modified", "Location", "WWW-Authenticate",
                    "X-Frame-Options", "X-Transmission-Session-Id", "X-Transmission-Rpc-Version")
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
               "trailer", "transfer-encoding", "upgrade", "content-length"}


def end_to_end(headers):
    connection = {name.strip().lower() for name in headers.get("Connection", "").split(",")}
    return [(k, v) for k, v in headers.items() if k.lower() not in HOP_HEADERS | connection]


class Gateway(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def handle(self):
        self.connection.settimeout(30)
        if isinstance(self.server, ThreadingUnixStreamServer):
            # One private HTTP/1.1 connection spans the worker's final check and
            # dispatch. A disconnected worker cannot release this mid-daemon-call.
            with ORDER:
                super().handle()
        else:
            super().handle()

    def log_message(self, *args):
        pass  # RPC payloads, query strings and credentials are private.

    def forward(self):
        path = urlsplit(self.path).path.rstrip("/")
        if not (path == "/transmission/rpc" or path == "/transmission/web" or path.startswith("/transmission/web/")):
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            if length < 0 or self.headers.get("Transfer-Encoding"):
                raise ValueError
        except ValueError:
            self.send_error(400)
            return
        if length > 64 * 1024 * 1024:
            self.send_error(413)
            return
        body = self.rfile.read(length)
        headers = dict(end_to_end(self.headers))
        # Serialize complete RPC requests, including batches, legacy RPC and
        # remove/re-add of the same hash. A client disconnect cannot cut the lock short.
        worker = isinstance(self.server, ThreadingUnixStreamServer)
        asset = path.startswith("/transmission/web") and self.command in ("GET", "HEAD")
        read = asset or (path == "/transmission/rpc" and self.read_only_rpc(body))
        conn = http.client.HTTPConnection("127.0.0.1", 9092, timeout=UPSTREAM_TIMEOUT)
        try:
            with nullcontext() if worker or read else ORDER:
                try:
                    conn.connect()
                except OSError:
                    self.send_response(503)
                    self.send_header("Content-Length", "0")
                    self.send_header("X-Seedbox-Dispatch", "not-sent")
                    self.end_headers()
                    return
                # Leave the marker in place after any uncertain write, including
                # a worker dispatch. Later requests must never clear an old marker.
                mark = not read and not UNCERTAIN_WRITER.exists()
                if mark:
                    UNCERTAIN_WRITER.touch()
                # Finish the daemon call even if the downstream client goes away.
                deadline = threading.Timer(UPSTREAM_TIMEOUT, expire, args=(conn.sock,))
                deadline.start()
                try:
                    conn.request(self.command, self.path, body, headers)
                    reply = conn.getresponse()
                    result = reply.read()
                finally:
                    deadline.cancel()
                if mark:
                    UNCERTAIN_WRITER.unlink()
            length = int(reply.getheader("Content-Length", "0")) if self.command == "HEAD" else len(result)
            self.send_response(reply.status)
            for key in RESPONSE_HEADERS:
                value = reply.getheader(key)
                if value is not None:
                    self.send_header(key, value.replace("\r", "").replace("\n", ""))
            self.send_header("Content-Length", str(length))
            self.end_headers()
            self.wfile.write(result)
        except (OSError, http.client.HTTPException):
            self.send_error(502)
        finally:
            conn.close()

    def read_only_rpc(self, body):
        if (self.command != "POST" or self.path != "/transmission/rpc"
                or self.headers.get("Content-Encoding")):
            return False
        try:
            msg = json.loads(body, object_pairs_hook=unique_fields)
        except (ValueError, UnicodeError):
            return False
        return isinstance(msg, dict) and msg.get("jsonrpc") == "2.0" and msg.get("method") in (
            "torrent_get", "session_get", "session_stats", "group_get", "free_space", "port_test",
        )

    do_GET = do_POST = do_HEAD = do_OPTIONS = forward


if __name__ == "__main__":
    os.umask(0o177)
    path = RPC_DIR / "worker.sock"
    path.unlink(missing_ok=True)
    # Only the enrolled worker shares this owner-only volume with the torrent client.
    private = ThreadingUnixStreamServer(str(path), Gateway)
    threading.Thread(target=private.serve_forever, daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", 9091), Gateway).serve_forever()
