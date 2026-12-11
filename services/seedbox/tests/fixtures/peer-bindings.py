"""Check port conflict and recovery inside the disposable Transmission container."""

import socket
import subprocess
import sys


address = sys.argv[1]
for protocol in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
    with socket.socket(socket.AF_INET, protocol) as occupied:
        occupied.bind((address, 0))
        if protocol == socket.SOCK_STREAM:
            occupied.listen()
        port = str(occupied.getsockname()[1])
        sync = [sys.executable, "/seedbox/sync-peer-port.py", port, address]
        result = subprocess.run(sync, capture_output=True, text=True, timeout=20)
        assert result.returncode and "peer socket belongs to another process" in result.stderr, result.stderr

    # Retry with the same RPC setting and the same running daemon after release.
    subprocess.run(sync, check=True, timeout=20)
print("Transmission acquired both peer sockets after independent TCP and UDP bind conflicts cleared.")
