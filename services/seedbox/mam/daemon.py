"""Private transport shared by the stock-client gateway and the recovery worker."""

import http.client
from pathlib import Path
import socket


RPC_DIR = Path("/run/seedbox-rpc")
UNCERTAIN_WRITER = RPC_DIR / "uncertain-writer"


class NotSent(OSError):
    """The gateway or daemon positively rejected the RPC before execution."""


class DaemonConnection(http.client.HTTPConnection):
    def __init__(self, timeout=15):
        super().__init__("localhost", timeout=timeout)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(RPC_DIR / "worker.sock"))
