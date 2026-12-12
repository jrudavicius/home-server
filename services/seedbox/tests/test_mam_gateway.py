"""Exercise the gateway's ordering and timeout behavior without a network listener."""

from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
from socketserver import ThreadingUnixStreamServer
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mam"))
import gateway


def request(method=None, worker=False, body=None):
    handler = gateway.Gateway.__new__(gateway.Gateway)
    handler.server = Mock(spec=ThreadingUnixStreamServer) if worker else object()
    handler.path = "/transmission/rpc" if method else "/transmission/web/app.js"
    handler.command = "POST" if method else "GET"
    if body is None:
        body = json.dumps(dict(jsonrpc="2.0", method=method, id=1)).encode() if method else b""
    handler.headers = {"Content-Length": str(len(body))}
    handler.rfile, handler.wfile = BytesIO(body), BytesIO()
    handler.send_response = Mock()
    handler.send_header = handler.end_headers = Mock()
    handler.send_error = Mock()
    return handler


def upstream():
    conn = Mock()
    reply = conn.getresponse.return_value
    reply.status = 200
    reply.getheader.return_value = None
    reply.read.return_value = b"{}"
    return conn


class GatewayOrdering(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.marker = Path(directory) / "uncertain"
        self.enterContext(patch.object(gateway, "UNCERTAIN_WRITER", self.marker))
        self.connect = self.enterContext(patch.object(gateway.http.client, "HTTPConnection"))

    def test_slow_read_does_not_block_refresh_pause_or_assets(self):
        entered, release = threading.Event(), threading.Event()
        slow = upstream()

        def wait():
            entered.set()
            release.wait(5)
            return b"{}"

        slow.getresponse.return_value.read.side_effect = wait
        self.connect.side_effect = [slow, upstream(), upstream(), upstream()]
        with ThreadPoolExecutor(max_workers=2) as pool:
            reading = pool.submit(request("port_test").forward)
            try:
                self.assertTrue(entered.wait(2))
                for method in ("torrent_get", "torrent_stop", None):
                    pool.submit(request(method).forward).result(timeout=2)
                self.assertFalse(reading.done())
            finally:
                release.set()
            reading.result(timeout=2)
        self.assertFalse(self.marker.exists())

    def test_writes_batches_and_ambiguous_requests_stay_serialized(self):
        for body in (None, b"[]", b'{"method":"torrent_get"}',
                     b'{"jsonrpc":"2.0","method":"torrent_set","method":"torrent_get"}'):
            with self.subTest(body=body):
                conn = self.connect.return_value = upstream()

                def inspect(*args):
                    self.assertTrue(gateway.ORDER.locked())
                    self.assertTrue(self.marker.exists())

                conn.request.side_effect = inspect
                request("torrent_set", body=body).forward()
                conn.request.assert_called_once()
                self.assertFalse(self.marker.exists())

    def test_uncertain_write_releases_lock_and_preserves_marker(self):
        for worker in (False, True):
            with self.subTest(worker=worker):
                self.marker.unlink(missing_ok=True)
                conn = self.connect.return_value = upstream()
                conn.getresponse.side_effect = TimeoutError
                handler = request("torrent_reannounce" if worker else "torrent_set", worker)
                handler.forward()
                handler.send_error.assert_called_once_with(502)
                self.assertTrue(self.marker.exists())
                self.assertFalse(gateway.ORDER.locked())
                self.connect.return_value = upstream()
                request("torrent_stop").forward()
                self.assertTrue(self.marker.exists())

    def test_stalled_read_has_a_deadline_without_suspending_recovery(self):
        conn = self.connect.return_value = upstream()
        expired = threading.Event()
        conn.sock.shutdown.side_effect = lambda *_: expired.set()

        def wait_for_deadline():
            self.assertTrue(expired.wait(2))
            raise TimeoutError

        conn.getresponse.side_effect = wait_for_deadline
        handler = request("port_test")
        with patch.object(gateway, "UPSTREAM_TIMEOUT", 0.02):
            handler.forward()
        self.assertEqual(self.connect.call_args.kwargs["timeout"], 0.02)
        conn.sock.settimeout.assert_not_called()
        handler.send_error.assert_called_once_with(502)
        self.assertFalse(self.marker.exists())
