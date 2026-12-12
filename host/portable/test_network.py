#!/usr/bin/env python3
"""Exercise the guard in isolated Linux namespaces; never changes host routes."""

import json
import os
from pathlib import Path
import subprocess

import network
from test_peer_ingress import check_peer_ingress


def run(*args, ok=True, **kwargs):
    return subprocess.run(args, check=ok, capture_output=True, text=True, **kwargs)


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run as root on Linux; all test networking stays in temporary namespaces")
    prefix = f"hs-vpn-{os.getpid()}"
    pi, outside, app, replacement = (prefix + suffix for suffix in ("-pi", "-wan", "-app", "-new"))
    created = []
    servers = []
    checks = 0

    def ns(name, *args, **kwargs):
        return run("ip", "netns", "exec", name, *args, **kwargs)

    def ping(name, destination, expect=True):
        nonlocal checks
        result = ns(name, "ping", "-n", "-c", "1", "-W", "1", destination, ok=False)
        if (result.returncode == 0) != expect:
            raise AssertionError(f"{name}: ping {destination}, expected success={expect}")
        checks += 1

    def check_wan_probes(phase):
        nonlocal checks
        ruleset = json.loads(ns(outside, "nft", "-j", "list", "table", "inet", "probe").stdout)
        counters = [entry["counter"] for entry in ruleset["nftables"] if "counter" in entry]
        packets = {counter["name"]: counter["packets"] for counter in counters}
        # Only the unguarded baseline may appear in any WAN counter.
        if packets != {"public_ping": 2, "dns": 2, "updater_http": 2, "updater_dns": 2, "ipv6_ping": 1}:
            raise AssertionError(f"{phase}: ordinary uplink saw {packets}, expected only the unguarded probes")
        checks += 1

    def pair(left, left_if, left_ip, right, right_if, right_ip, suffix):
        first, second = f"hs{os.getpid()}{suffix}a", f"hs{os.getpid()}{suffix}b"
        run("ip", "link", "add", first, "type", "veth", "peer", "name", second)
        run("ip", "link", "set", first, "netns", left)
        run("ip", "link", "set", second, "netns", right)
        for name, old, new, address in ((left, first, left_if, left_ip), (right, second, right_if, right_ip)):
            ns(name, "ip", "link", "set", old, "name", new)
            if address:
                ns(name, "ip", "address", "add", address, "dev", new)
            ns(name, "ip", "link", "set", new, "up")

    def echo(address, port):
        code = """import socket,sys
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.bind((sys.argv[1],int(sys.argv[2])))
print('ready',flush=True)
while True:
 data,peer=s.recvfrom(2048)
 s.sendto(data,peer)
"""
        proc = subprocess.Popen(
            ["ip", "netns", "exec", outside, "python3", "-u", "-c", code, address, str(port)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        servers.append(proc)
        if proc.stdout.readline().strip() != "ready":
            raise RuntimeError("Test UDP listener failed")

    def udp(name, address, port, mark=0, expect=True):
        nonlocal checks
        code = """import socket,sys
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
s.settimeout(0.7)
if int(sys.argv[3]): s.setsockopt(socket.SOL_SOCKET,socket.SO_MARK,int(sys.argv[3]))
s.sendto(b'guard-test',(sys.argv[1],int(sys.argv[2])))
try:
 data,peer=s.recvfrom(1024)
 sys.exit(0 if data==b'guard-test' else 2)
except TimeoutError: sys.exit(1)
"""
        result = ns(name, "python3", "-c", code, address, str(port), str(mark), ok=False)
        if (result.returncode == 0) != expect:
            raise AssertionError(f"{name}: UDP {address}:{port}, mark={mark}, expected success={expect}")
        checks += 1

    def contact_from_bridge(expected_exit=None, blocked=False):
        # Two container addresses on the protected bridge represent the torrent client
        # and updater. The API fixture returns the source it actually observed.
        for client, source in ((app, "172.30.0.2"), (replacement, "172.30.0.3")):
            result = ns(client, "python3", "-c", """
from http.client import HTTPConnection
import socket, sys
source = sys.argv[1]
dns = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
dns.bind((source, 0))
dns.settimeout(0.6)
# DNS query for A fixture.test. (the local fixture echoes the datagram).
query = bytes.fromhex("010001000001000000000000076669787475726504746573740000010001")
dns.sendto(query, ("203.0.113.9", 53))
try:
    print("dns" if dns.recv(512) == query else "invalid")
except OSError:
    print("blocked")
try:
    http = HTTPConnection("203.0.113.9", 8080, timeout=0.6, source_address=(source, 0))
    http.request("GET", "/")
    print(http.getresponse().read().decode())
except OSError:
    print("blocked")
""", source).stdout.splitlines()
            expected = ["blocked", "blocked"] if blocked else ["dns", expected_exit or source]
            if result != expected:
                raise AssertionError(f"Fixture contact from {source}: {result}, expected {expected}")

    try:
        for name in (pi, outside, app, replacement):
            run("ip", "netns", "add", name)
            created.append(name)
            ns(name, "ip", "link", "set", "lo", "up")
        pair(pi, "eth0", "192.168.50.2/24", outside, "wan0", "192.168.50.1/24", "w")
        ns(pi, "ip", "link", "add", "br-test", "type", "bridge")
        ns(pi, "ip", "address", "add", "172.30.0.1/24", "dev", "br-test")
        ns(pi, "ip", "link", "set", "br-test", "up")
        for name, iface, ip, suffix in ((app, "veth-old", "172.30.0.2/24", "a"),
                                        (replacement, "veth-new", "172.30.0.3/24", "b")):
            pair(pi, iface, None, name, "eth0", ip, suffix)
            ns(pi, "ip", "link", "set", iface, "master", "br-test")
            ns(name, "ip", "route", "add", "default", "via", "172.30.0.1")
            ns(name, "sysctl", "-qw", "net.ipv6.conf.all.disable_ipv6=1")
        pair(pi, "wg-proton", "10.2.0.2/24", outside, "vpn0", "10.2.0.1/24", "p")
        pair(pi, "wg-netcup", "10.77.77.2/24", outside, "mgmt0", "10.77.77.3/24", "m")
        for address in ("203.0.113.9/32", "192.0.2.10/32", "198.51.100.10/32"):
            ns(outside, "ip", "address", "add", address, "dev", "lo")
        ns(pi, "ip", "route", "add", "default", "via", "192.168.50.1")
        ns(pi, "sysctl", "-qw", "net.ipv4.ip_forward=1")
        ns(outside, "ip", "route", "add", "172.30.0.0/24", "via", "192.168.50.2")
        ns(pi, "ip", "-6", "address", "add", "fd00:50::2/64", "dev", "eth0", "nodad")
        ns(outside, "ip", "-6", "address", "add", "fd00:50::1/64", "dev", "wan0", "nodad")
        ns(outside, "ip", "-6", "address", "add", "2001:db8::9/128", "dev", "lo", "nodad")
        ns(pi, "ip", "-6", "route", "add", "default", "via", "fd00:50::1")
        for address, port in (("203.0.113.9", 53), ("192.168.50.1", 53), ("192.0.2.10", 51820), ("198.51.100.10", 51820)):
            echo(address, port)
        api = subprocess.Popen(["ip", "netns", "exec", outside, "python3", "-u", "-c", """
from http.server import BaseHTTPRequestHandler, HTTPServer
class Exit(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(self.client_address[0].encode())
    def log_message(self, *args): pass
server = HTTPServer(("203.0.113.9", 8080), Exit)
print("ready", flush=True)
server.serve_forever()
"""], stdout=subprocess.PIPE, text=True)
        servers.append(api)
        assert api.stdout.readline().strip() == "ready"
        # Observe requests on the WAN side, independently of whether a reply can reach the sender.
        ns(outside, "nft", "-f", "-", input="""table inet probe {
            counter public_ping {}
            counter dns {}
            counter updater_http {}
            counter updater_dns {}
            counter ipv6_ping {}
            chain observe {
                type filter hook prerouting priority raw; policy accept;
                iifname "wan0" ip6 daddr 2001:db8::9 icmpv6 type echo-request counter name ipv6_ping
                iifname "wan0" ip daddr 203.0.113.9 icmp type echo-request counter name public_ping
                iifname "wan0" ip daddr 192.168.50.1 udp dport 53 counter name dns
                iifname "wan0" ip daddr 203.0.113.9 tcp dport 8080 tcp flags syn counter name updater_http
                iifname "wan0" ip daddr 203.0.113.9 udp dport 53 counter name updater_dns
            }
        }""")
        ping(pi, "203.0.113.9")
        ping(app, "203.0.113.9")
        ping(pi, "2001:db8::9")
        udp(pi, "192.168.50.1", 53)
        udp(app, "192.168.50.1", 53)
        contact_from_bridge()
        check_wan_probes("unguarded baseline")

        config = json.loads((Path(__file__).parent / "portable-network.example.json").read_text())
        policy = network.render(config, ["192.168.50.0/24"])
        ns(pi, "/usr/sbin/nft", "-f", "-", input=policy)
        ping(pi, "203.0.113.9", False)
        ping(app, "203.0.113.9", False)
        ping(pi, "2001:db8::9", False)
        udp(pi, "192.168.50.1", 53, expect=False)
        udp(app, "192.168.50.1", 53, expect=False)
        ping(app, "2001:db8::9", False)
        contact_from_bridge(blocked=True)
        check_wan_probes("guarded startup")
        ping(outside, "192.168.50.2")
        ping(outside, "10.77.77.2")
        udp(pi, "192.0.2.10", 51820, mark=51821)
        udp(pi, "192.0.2.10", 51820, expect=False)
        udp(pi, "198.51.100.10", 51820, mark=51822)
        udp(pi, "198.51.100.10", 51820, mark=51821, expect=False)

        ns(pi, "ip", "route", "add", "203.0.113.9/32", "via", "10.2.0.1")
        ns(outside, "ip", "route", "replace", "172.30.0.0/24", "via", "10.2.0.2")
        ping(pi, "203.0.113.9")
        ping(app, "203.0.113.9")
        ns(pi, "nft", "-f", "-", input="""table ip fixture_nat {
            chain postroute {
                type nat hook postrouting priority srcnat;
                oifname "wg-proton" ip saddr 172.30.0.0/24 masquerade
            }
        }""")
        contact_from_bridge(expected_exit="10.2.0.2")
        ns(pi, "nft", "delete", "table", "ip", "fixture_nat")
        check_peer_ingress(pi, outside, app, replacement, ns, policy)
        ns(pi, "ip", "route", "del", "203.0.113.9/32")
        ns(pi, "ip", "link", "set", "wg-proton", "down")
        ns(outside, "ip", "route", "replace", "172.30.0.0/24", "via", "192.168.50.2")
        ping(pi, "203.0.113.9", False)
        ping(app, "203.0.113.9", False)
        udp(app, "192.168.50.1", 53, expect=False)
        ping(app, "2001:db8::9", False)
        contact_from_bridge(blocked=True)
        check_wan_probes("protected route lost")
        ping(outside, "10.77.77.2")
        print(f"Passed {checks} isolated kernel checks: host/container egress, DNS, IPv6, marked transport, LAN and management")
    finally:
        for proc in servers:
            proc.terminate()
            proc.wait(timeout=5)
        for name in reversed(created):
            run("ip", "netns", "delete", name, ok=False)


if __name__ == "__main__":
    main()
