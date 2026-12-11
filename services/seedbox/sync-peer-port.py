"""Reconcile Transmission over loopback inside the running torrent client."""

import base64
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import struct
import sys


def synchronize(port, address):
    password = Path(os.environ["FILE__PASS"]).read_text().rstrip("\n")
    auth = base64.b64encode(f"{os.environ['USER']}:{password}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Content-Type": "application/json"}
    expected = {"peer_port": port, "peer_port_random_on_start": False, "port_forwarding_enabled": False}

    def rpc(method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        for _ in range(2):
            conn = HTTPConnection("127.0.0.1", 9091, timeout=12)
            try:
                conn.request("POST", "/transmission/rpc", body, headers)
                response = conn.getresponse()
                data = response.read()
                if response.status == 409:
                    headers["X-Transmission-Session-Id"] = response.getheader("X-Transmission-Session-Id")
                    continue
                if response.status == 200:
                    return json.loads(data)["result"]
                break
            finally:
                conn.close()
        raise RuntimeError("local RPC unavailable")

    query = {"fields": list(expected)}
    if rpc("session_get", query) != expected:
        rpc("session_set", expected)
        if rpc("session_get", query) != expected:
            raise RuntimeError("peer settings did not take effect")

    # A successful session_set alone does not prove that the sockets could bind.
    for protocol, state in (("tcp", "0A"), ("udp", "07")):
        for line in Path("/proc/net", protocol).read_text().splitlines()[1:]:
            _, local, _, status, *_ = line.split()
            ip, number = local.split(":")
            bound = socket.inet_ntoa(struct.pack("=I", int(ip, 16)))
            if status == state and int(number, 16) == port and bound in ("0.0.0.0", address):
                break
        else:
            raise RuntimeError(f"peer {protocol} socket unavailable")


if __name__ == "__main__":
    synchronize(int(sys.argv[1]), sys.argv[2])
