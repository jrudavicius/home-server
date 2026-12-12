"""Kernel peer-flow checks using the isolated topology in test_network.py."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, ExitStack
import ctypes
from dataclasses import replace
from ipaddress import IPv4Address
from pathlib import Path
import socket
import struct
import threading
import time
from unittest.mock import patch

import seedbox_peer as peer


@contextmanager
def netns(name):
    # Sockets keep their network namespace after the calling thread returns.
    setns = ctypes.CDLL(None, use_errno=True).setns
    with open("/proc/thread-self/ns/net", "rb") as previous, open(f"/run/netns/{name}", "rb") as target:
        if setns(target.fileno(), 0) != 0:
            raise OSError(ctypes.get_errno(), "enter network namespace")
        try:
            yield
        finally:
            if setns(previous.fileno(), 0) != 0:
                raise OSError(ctypes.get_errno(), "restore network namespace")


def check_peer_ingress(pi, outside, old, new, ns, guard_policy):
    tcp, udp = socket.SOCK_STREAM, socket.SOCK_DGRAM
    tunnel = "10.2.0.2"
    old_ip, new_ip = "172.30.0.2", "172.30.0.3"
    port = 45123
    # Exercise the real DOCKER-USER handoff ahead of a default unpublished-port drop.
    ns(pi, "iptables", "-N", "DOCKER-USER")
    ns(pi, "iptables", "-A", "FORWARD", "-j", "DOCKER-USER")
    ns(pi, "iptables", "-A", "FORWARD", "-m", "conntrack", "--ctstate", "ESTABLISHED,RELATED", "-j", "ACCEPT")
    ns(pi, "iptables", "-A", "FORWARD", "-o", "br-test", "-j", "DROP")

    with ExitStack() as cleanup:
        def bound(name, proto, ip, number=0):
            with netns(name):
                sock = cleanup.enter_context(socket.socket(socket.AF_INET, proto))
                sock.settimeout(0.5)
                sock.bind((ip, number))
                return sock

        def connected(client_ns, client_ip, server_ns, server_ip, number=0, public_ip=None):
            listener = bound(server_ns, tcp, server_ip, number)
            listener.listen()
            client = bound(client_ns, tcp, client_ip)
            client.connect((public_ip or server_ip, listener.getsockname()[1]))
            server = cleanup.enter_context(listener.accept()[0])
            server.settimeout(0.5)
            return client, server

        def nothing_received(sock):
            try:
                data = sock.recv(256)
            except TimeoutError:
                return
            raise AssertionError(f"unexpected delivery at {sock.getsockname()}: {data!r}")

        gateway = bound(outside, udp, *peer.GATEWAY)
        gateway.settimeout(3)
        forwarder = peer.Forwarder()
        with netns(pi):
            first = peer.Target(socket.if_nametoindex("wg-proton"), IPv4Address(tunnel),
                                socket.if_nametoindex("br-test"), IPv4Address(old_ip), "old", "boot1")

        def activate(target, number, ttl, *, refresh_during_sync=False):
            def allocate():
                for op in (1, 2):
                    request, sender = gateway.recvfrom(256)
                    assert sender[0] == str(target.tunnel_ip)
                    assert request == struct.pack("!BBHHHI", 0, op, 0, 0, 1, 60)
                    gateway.sendto(struct.pack("!BBHIHHI", 0, 128 + op, 0, 99, 0, number, ttl), sender)

            def synchronize(*_):
                if refresh_during_sync:
                    peer.nft(f"delete table {peer.TABLE}\n" + guard_policy)

            with ThreadPoolExecutor(1) as pool:
                replies = pool.submit(allocate)
                with (
                    netns(pi),
                    patch.object(peer, "discover", return_value=target),
                    patch.object(peer, "sync_client", side_effect=synchronize) as sync,
                ):
                    forwarder.reconcile()
                    assert peer.lease_installed(number) == (not refresh_during_sync), forwarder.status
                replies.result()
            sync.assert_called_once_with(target, number)
            if refresh_during_sync:
                assert forwarder.lease is None, "grant survived replacement of its guard table"
            else:
                assert forwarder.lease and forwarder.lease.port == number, forwarder.status

        activate(first, port + 1, 60, refresh_during_sync=True)
        activate(first, port, 12)
        print("Same-address guard refresh rejected the pending grant; a fresh TCP/UDP allocation restored ingress")
        old_listener = bound(old, udp, old_ip, port)
        new_listener = bound(new, udp, new_ip, port)
        remote = bound(outside, udp, "10.2.0.1")
        remote.sendto(b"first", (tunnel, port))
        data, sender = old_listener.recvfrom(256)
        assert data == b"first"
        old_listener.sendto(b"old", sender)
        assert remote.recv(256) == b"old"
        old_peer, old_tcp = connected(outside, "10.2.0.1", old, old_ip, port, tunnel)
        old_peer.sendall(b"before")
        assert old_tcp.recv(256) == b"before"

        # Probe both local addresses and direct routes to the container on each uplink.
        for source, host in (("192.168.50.1", "192.168.50.2"), ("10.77.77.3", "10.77.77.2")):
            ns(outside, "ip", "route", "replace", "172.30.0.0/24", "via", host)
            probe = bound(outside, udp, source)
            for dest in (host, old_ip):
                probe.sendto(b"wrong interface", (dest, port))
            nothing_received(old_listener)
        ns(outside, "ip", "route", "replace", "172.30.0.0/24", "via", tunnel)
        host_rpc = bound(pi, tcp, tunnel, 9091)
        host_rpc.listen()
        probe = bound(outside, tcp, "10.2.0.1")
        assert probe.connect_ex((tunnel, 9091)) != 0, "host RPC reachable through Proton"

        # An outbound TCP connection shares the old bridge endpoint and Proton interface.
        # Its next bytes originate outside; a conntrack flush would lose its reply path.
        control_client, control_server = connected(old, old_ip, outside, "10.2.0.1")
        control_client.sendall(b"control")
        assert control_server.recv(256) == b"control"
        initial = forwarder.lease
        time.sleep(max(0, initial.renew_at - time.monotonic()))
        activate(first, port, 60)
        time.sleep(max(0, initial.expires - time.monotonic()) + 0.1)
        remote.sendto(b"renewed", (tunnel, port))
        assert old_listener.recv(256) == b"renewed"
        cutover, stop, sent_after = threading.Event(), threading.Event(), threading.Event()

        def send_continuously():
            while not stop.is_set():
                after = cutover.is_set()
                remote.sendto(b"after" if after else b"before", (tunnel, port))
                if after:
                    sent_after.set()
                stop.wait(0.015)

        with ThreadPoolExecutor(1) as pool:
            stream = pool.submit(send_continuously)
            try:
                assert old_listener.recv(256) == b"before"
                replacement = replace(first, client_ip=IPv4Address(new_ip), container_id="replacement")
                activate(replacement, port, 9)
                cutover.set()
                assert sent_after.wait(1)
                new_peer = bound(outside, udp, "10.2.0.1")
                new_peer.sendto(b"replacement", (tunnel, port))
                data, sender = new_listener.recvfrom(256)
                assert data == b"replacement"
                new_listener.sendto(b"new", sender)
                assert new_peer.recv(256) == b"new"
                active, new_tcp = connected(outside, "10.2.0.1", new, new_ip, port, tunnel)
                active.sendall(b"active")
                assert new_tcp.recv(256) == b"active"
                old_peer.sendall(b"after")
                nothing_received(old_tcp)
                control_server.sendall(b"survived")
                assert control_client.recv(256) == b"survived"
                # Read on the retired destination, including datagrams queued before cutover.
                old_listener.settimeout(0.15)
                try:
                    while True:
                        assert old_listener.recv(256) == b"before", "UDP delivered to retired destination"
                except TimeoutError:
                    pass
            finally:
                stop.set()
                stream.result()
        print("Same-port replacement passed: sending UDP and established TCP retired, new peer reached replacement, control TCP survived")

        # Suspend the reconciler past expiry. The kernel alone must revoke both flows.
        time.sleep(max(0, forwarder.lease.expires - time.monotonic()) + 0.1)
        with netns(pi):
            assert not peer.lease_installed(port)
        active.sendall(b"expired")
        new_peer.sendto(b"expired", (tunnel, port))
        nothing_received(new_tcp)
        nothing_received(new_listener)
        control_server.sendall(b"still connected")
        assert control_client.recv(256) == b"still connected"
        ns(pi, "ip", "address", "add", "10.2.0.9/32", "dev", peer.TUNNEL)
        moved = replace(replacement, tunnel_ip=IPv4Address("10.2.0.9"))
        activate(moved, port + 1, 60)
        fresh = bound(new, udp, new_ip, port + 1)
        remote.sendto(b"old address", (tunnel, port + 1))
        nothing_received(fresh)
        remote.sendto(b"reconnected", ("10.2.0.9", port + 1))
        assert fresh.recv(256) == b"reconnected"
        new_peer.sendto(b"old port", ("10.2.0.9", port))
        nothing_received(new_listener)
        # Exercise systemd's stop command with the last flow still in conntrack.
        ns(pi, "python3", str(Path(__file__).with_name("seedbox_peer.py")), "clear")
        assert "home-server-seedbox-peer" not in ns(pi, "iptables", "-S", "DOCKER-USER").stdout
        remote.sendto(b"stopped", ("10.2.0.9", port + 1))
        nothing_received(fresh)
        control_server.sendall(b"survived stop")
        assert control_client.recv(256) == b"survived stop"
        activate(moved, port + 1, 60)
        print("Renewal, expiry, reconnection and stop passed with the control connection intact")
