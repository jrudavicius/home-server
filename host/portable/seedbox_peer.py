#!/usr/bin/env python3
"""Renew Proton's Seedbox peer lease and reconcile the host and torrent client."""

import argparse
from dataclasses import dataclass
from ipaddress import IPv4Address
import json
import os
import re
import socket
import struct
import subprocess
import time


TUNNEL = "wg-proton"
GATEWAY = ("10.2.0.1", 5351)
CLIENT = "seedbox-torrent-client"
TABLE = "inet home_server_portable"
PEER_BIT = "0x40000000"
POLL = 5
LIFETIME = 60
NFT_TIMEOUT = 2
NATPMP_TIMEOUT = 2
SYNC_TIMEOUT = 20
# Allow a client check, both gateway replies, and time for the installed-port
# lookup, request marker, publication and the previous rule's early expiry.
RENEWAL_HEADROOM = SYNC_TIMEOUT + 2 * NATPMP_TIMEOUT + 4 * NFT_TIMEOUT
# The guard checks the complete live path before Docker's filter at priority 0.
DOCKER_RULE = ["-i", TUNNEL, "-o", "br-+", "-m", "conntrack", "--ctdir", "ORIGINAL",
               "--ctstate", "DNAT", "-m", "connmark", "--mark", f"{PEER_BIT}/{PEER_BIT}",
               "-m", "comment", "--comment", "home-server-seedbox-peer", "-j", "ACCEPT"]


@dataclass(frozen=True)
class Target:
    tunnel_index: int
    tunnel_ip: IPv4Address
    bridge_index: int
    client_ip: IPv4Address
    container_id: str
    started_at: str


@dataclass(frozen=True)
class Lease:
    port: int
    renew_at: float
    expires: float


def run(*args, timeout=5, **kwargs):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=timeout, **kwargs)


def discover():
    link, = json.loads(run("ip", "-j", "-4", "address", "show", "dev", TUNNEL).stdout)
    if "UP" not in link["flags"]:
        raise ValueError("tunnel down")
    address, = [a["local"] for a in link["addr_info"] if a["scope"] == "global"]
    # Inspect only the running identity and its endpoint on the provisioned bridge.
    fields = ('{{.Id}} {{.State.Running}} {{.State.StartedAt}} '
              '{{with index .NetworkSettings.Networks "seedbox_vpn"}}{{.IPAddress}} {{.NetworkID}}{{end}}')
    cid, running, started, dest, net = run("docker", "container", "inspect", "-f", fields, CLIENT).stdout.split()
    if running != "true" or not all(re.fullmatch(r"[a-f0-9]{64}", s) for s in (cid, net)):
        raise ValueError("torrent client unavailable")
    option = '{{with index .Options "com.docker.network.bridge.name"}}{{.}}{{end}}'
    name = run("docker", "network", "inspect", "-f", option, net).stdout.strip() or "br-" + net[:12]
    if not name.startswith("br-"):
        raise ValueError("bridge outside the host guard")
    bridge = socket.if_nametoindex(name)
    return Target(link["ifindex"], IPv4Address(address), bridge, IPv4Address(dest), cid, started)


def allocation(target):
    # Proton's 'natpmpc -a 1 0 {udp,tcp} 60': internal port 0, suggested public port 1.
    # A connected, device- and source-bound socket accepts only this gateway's replies.
    started = time.monotonic()
    grants = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, TUNNEL.encode() + b"\0")
        sock.bind((str(target.tunnel_ip), 0))
        sock.settimeout(NATPMP_TIMEOUT)
        sock.connect(GATEWAY)
        for opcode in (1, 2):
            sock.send(struct.pack("!BBHHHI", 0, opcode, 0, 0, 1, LIFETIME))
            version, reply, result, epoch, internal, port, seconds = struct.unpack("!BBHIHHI", sock.recv(256))
            if (version, reply, result, internal) != (0, opcode + 128, 0, 0):
                raise ValueError("invalid or rejected NAT-PMP reply")
            if port < 1024 or port == 9091 or seconds == 0:
                raise ValueError("unsafe port or expired lease")
            grants.append((port, seconds, epoch))
    (port, udp_seconds, udp_epoch), (tcp_port, tcp_seconds, tcp_epoch) = grants
    if port != tcp_port or tcp_epoch < udp_epoch:
        raise ValueError("inconsistent TCP/UDP allocation")
    lifetime = min(LIFETIME, udp_seconds, tcp_seconds)
    # Keep short grants on a regular polling cadence, at most half a grant apart.
    renew_after = min(lifetime / 2, max(POLL, lifetime - RENEWAL_HEADROOM))
    return Lease(port, started + renew_after, started + lifetime)


def nft(script, timeout=NFT_TIMEOUT):
    subprocess.run(["/usr/sbin/nft", "-f", "-"], input=script, check=True,
                   capture_output=True, text=True, timeout=timeout)


def policy(target=None, port=None, lifetime_ms=None):
    # One transaction replaces only the objects owned by this service.
    rules = [f"flush chain {TABLE} seedbox_dnat", f"flush chain {TABLE} seedbox_forward",
             f"flush set {TABLE} seedbox_port"]
    if target is not None:
        inbound = f'iifname "{TUNNEL}" iif {target.tunnel_index}'
        outbound = f'oifname "{TUNNEL}" oif {target.tunnel_index}'
        protocols = "meta l4proto { tcp, udp }"
        tagged = f"ct mark & {PEER_BIT} != 0"
        tunnel = target.tunnel_ip
        dest = target.client_ip
        bridge = target.bridge_index
        rules.extend([
            f"add element {TABLE} seedbox_port {{ {port} timeout {lifetime_ms}ms }}",
            f"add rule {TABLE} seedbox_dnat {inbound} ip daddr {tunnel} fib daddr type local "
            f"{protocols} th dport @seedbox_port ct mark set ct mark | {PEER_BIT} dnat ip to {dest}",
            f"add rule {TABLE} seedbox_forward {tagged} ct direction original {inbound} oif {bridge} "
            f"ct original ip daddr {tunnel} ip daddr {dest} {protocols} th dport @seedbox_port accept",
            f"add rule {TABLE} seedbox_forward {tagged} ct direction reply iif {bridge} {outbound} "
            f"ct original ip daddr {tunnel} ip saddr {dest} {protocols} th sport @seedbox_port accept",
            # Directly routed packets have no Proton DNAT, including from the LAN and Netcup.
            f"add rule {TABLE} seedbox_forward ct direction original oif {bridge} ip daddr {dest} "
            f"{protocols} th dport {port} drop",
        ])
    return "\n".join(rules) + "\n"


def docker_filter(enable):
    args = ["iptables", "-w", "2"]
    if enable:
        run(*args, "-C", "FORWARD", "-j", "DOCKER-USER")
    check = subprocess.run([*args, "-C", "DOCKER-USER", *DOCKER_RULE], capture_output=True, timeout=5)
    if enable and check.returncode:
        run(*args, "-I", "DOCKER-USER", "1", *DOCKER_RULE)
    elif not enable and check.returncode == 0:
        run(*args, "-D", "DOCKER-USER", *DOCKER_RULE)


def sync_client(target, port):
    run("docker", "exec", target.container_id, "python3", "/seedbox/sync-peer-port.py",
        str(port), str(target.client_ip), timeout=SYNC_TIMEOUT)


def lease_installed(port):
    # A NetworkManager guard refresh clears peer state even when the tunnel
    # reconnects with the same interface index and address.
    result = subprocess.run(["/usr/sbin/nft", "get", "element", "inet", "home_server_portable",
                             "seedbox_port", "{", str(port), "}"], capture_output=True, timeout=NFT_TIMEOUT)
    return result.returncode == 0


class Forwarder:
    def __init__(self):
        self.target = None
        self.lease = None
        self.status = None

    def report(self, status):
        if self.status != status:
            print(status, flush=True)
            self.status = status

    def close(self):
        self.lease = None
        nft(policy())

    def reconcile(self):
        stage = "tunnel or Seedbox endpoint unavailable"
        try:
            target = discover()
            if target != self.target:
                self.close()
                self.target = target
            stage = "host forwarding unavailable"
            docker_filter(True)
            lease = self.lease
            checked_port = None
            if lease and time.monotonic() < lease.expires and lease_installed(lease.port):
                stage = "torrent client synchronization failed"
                sync_client(target, lease.port)
                checked_port = lease.port
            # Check the active port before requesting its next grant so a slow
            # successful check does not consume that new grant's lifetime.
            renew = checked_port is None or time.monotonic() >= lease.renew_at
            if renew:
                # Only this allocator can consume its pending request. Replacing
                # the guard table removes the marker, even on a same-IP reconnect.
                pending = f"element {TABLE} seedbox_pending {{ {os.getpid()} }}"
                stage = "host forwarding unavailable"
                nft(f"flush set {TABLE} seedbox_pending\nadd {pending}\n")
                # On first acquisition or a port change the check must follow
                # the grant. If it uses the renewal window, refresh once while
                # the check is current. A changed port still needs its own check.
                for _ in range(2):
                    stage = "allocation failed" if lease is None else "renewal failed"
                    lease = allocation(target)
                    if self.lease and (self.lease.port != lease.port or time.monotonic() >= self.lease.expires):
                        self.close()
                    if checked_port == lease.port:
                        break
                    stage = "torrent client synchronization failed"
                    sync_client(target, lease.port)
                    checked_port = lease.port
                    if not (lease.renew_at <= time.monotonic() < lease.expires):
                        break
            # Docker exec was addressed to the immutable ID. Check both endpoints
            # again before authorizing delivery to the IP read before the RPC.
            stage = "endpoint changed during synchronization"
            if discover() != target:
                raise ValueError(stage)
            if renew:
                # The kernel's relative timer starts at commit, after this calculation.
                remaining = lease.expires - time.monotonic()
                commit_budget = min(NFT_TIMEOUT, remaining / 10)
                lifetime_ms = int((remaining - commit_budget) * 1000)
                if lifetime_ms < 1:
                    stage = "lease expired during synchronization"
                    raise ValueError(stage)
                stage = "host forwarding unavailable"
                # A missing marker rejects the entire nft transaction.
                nft(f"delete {pending}\n" + policy(target, lease.port, lifetime_ms), timeout=commit_budget)
                self.lease = lease
                print(f"Synchronized TCP/UDP port {lease.port} with {remaining:.1f}s of lease remaining", flush=True)
            self.status = "active"
        except (OSError, ValueError, KeyError, struct.error, subprocess.SubprocessError):
            # Never log Docker metadata, RPC output, or raw provider responses.
            self.report(stage)
            self.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "clear"))
    args = parser.parse_args()
    if args.action == "clear":
        try:
            nft(policy())
        finally:
            docker_filter(False)
        return
    nft(policy())
    forwarder = Forwarder()
    while True:
        forwarder.reconcile()
        delay = POLL
        if forwarder.lease:
            delay = min(POLL, max(0.1, forwarder.lease.renew_at - time.monotonic()))
        time.sleep(delay)


if __name__ == "__main__":
    main()
