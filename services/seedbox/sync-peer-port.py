"""Reconcile Transmission over loopback inside the running torrent client."""

import base64
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys


def peer_sockets_ready(port, address):
    listeners = set()
    unverified = set()
    for protocol, state in (("tcp", "0A"), ("udp", "07")):
        for line in Path("/proc/net", protocol).read_text().splitlines()[1:]:
            fields = line.split()
            ip, number = fields[1].split(":")
            bound = socket.inet_ntoa(struct.pack("=I", int(ip, 16)))
            if fields[3] == state and int(number, 16) == port and bound in ("0.0.0.0", address):
                listeners.add(protocol)
                unverified.add(f"socket:[{fields[9]}]")

    pid, = subprocess.check_output(["pidof", "transmission-daemon"], text=True).split()
    daemon = Path("/proc", pid)
    if not (daemon / "exe").samefile("/usr/bin/transmission-daemon"):
        raise RuntimeError("torrent daemon identity unavailable")
    for fd in (daemon / "fd").iterdir():
        try:
            unverified.discard(os.readlink(fd))
        except FileNotFoundError:
            continue  # The daemon closed this descriptor while it was being read.
    if unverified:
        raise RuntimeError("peer socket belongs to another process")
    return listeners == {"tcp", "udp"}


def synchronize(port, address):
    password = Path(os.environ["FILE__PASS"]).read_text().rstrip("\n")
    # Read the private mount as the container user, then inspect the daemon's
    # descriptors as its own UID/GID under the container's existing permissions.
    if os.geteuid() == 0:
        os.setgroups([])
        os.setgid(int(os.environ["PGID"]))
        os.setuid(int(os.environ["PUID"]))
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
    elif not peer_sockets_ready(port, address):
        # 4.1.4 ignores a request to bind its current port. Once a conflict
        # clears, change away and back to force one bind attempt on this poll.
        try:
            rpc("session_set", {"peer_port": 0})
        finally:
            rpc("session_set", expected)
    else:
        return
    if rpc("session_get", query) != expected or not peer_sockets_ready(port, address):
        raise RuntimeError("peer settings or sockets unavailable")


if __name__ == "__main__":
    synchronize(int(sys.argv[1]), sys.argv[2])
