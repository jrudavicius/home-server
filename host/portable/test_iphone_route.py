#!/usr/bin/env python3
"""Verify the Netcup route with disposable WireGuard keys and Linux namespaces."""

import argparse
import configparser
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import tempfile

import network
import prepare


EXAMPLES = Path(__file__).with_name("iphone")
PHONE = "10.77.77.42"  # Exercise a choice other than the example's .4.


def run(*args, input=None):
    return subprocess.run(args, input=input, text=True, check=True, stdout=subprocess.PIPE).stdout.strip()


def namespace(name, cleanup):
    name = f"hs-iphone-{os.getpid()}-{name}"
    run("ip", "netns", "add", name)
    cleanup.callback(run, "ip", "netns", "del", name)
    run("ip", "-n", name, "link", "set", "lo", "up")
    return name


def configure(underlay, ns, interface, address, wg_config, routes=()):
    # Each UDP socket stays on the disposable underlay's loopback after the move.
    run("ip", "-n", underlay, "link", "add", interface, "type", "wireguard")
    run("ip", "-n", underlay, "link", "set", interface, "netns", ns)
    run("ip", "netns", "exec", ns, "wg", "setconf", interface, "/dev/stdin", input=wg_config)
    run("ip", "-n", ns, "address", "add", address, "dev", interface)
    run("ip", "-n", ns, "link", "set", interface, "up")
    for route in routes:
        run("ip", "-n", ns, "route", "add", route, "dev", interface)


def client(private_key, gateway_key, routes):
    return (f"[Interface]\nPrivateKey = {private_key}\n[Peer]\nPublicKey = {gateway_key}\n"
            f"Endpoint = 127.0.0.1:51820\nAllowedIPs = {','.join(routes)}\n")


def ping(ns, address, *, allowed=True):
    result = subprocess.run(["ip", "netns", "exec", ns, "ping", "-n", "-c", "1", "-W", "2", address],
                            capture_output=True, text=True)
    # ping exits 1 on packet loss. A setup or command error is a test failure.
    if result.returncode != (0 if allowed else 1):
        raise AssertionError(f"{ns} -> {address}, expected allowed={allowed}\n{result.stdout}{result.stderr}")


def check(tmp, cleanup):
    underlay, gateway, pi, mac, phone = [
        namespace(name, cleanup) for name in ("underlay", "gateway", "pi", "mac", "iphone")
    ]
    hub_key, mac_key, phone_key = [run("wg", "genkey") for _ in range(3)]
    hub_pub, mac_pub, phone_pub = [run("wg", "pubkey", input=k + "\n") for k in (hub_key, mac_key, phone_key)]

    proton = tmp / "proton.conf"
    proton.write_text(f"[Interface]\nPrivateKey = {run('wg', 'genkey')}\nAddress = 10.2.0.2/32\n"
                      f"DNS = 10.2.0.1\n[Peer]\nPublicKey = {hub_pub}\nAllowedIPs = 0.0.0.0/0\n"
                      "Endpoint = 192.0.2.10:51820\n")
    guard = tmp / "portable-network.json"
    paths, pi_pub = prepare.write_profiles(argparse.Namespace(
        management_endpoint="127.0.0.1", management_public_key=hub_pub,
        proton_config=proton, iphone_address=PHONE,
    ), tmp, guard)
    profile = configparser.ConfigParser()
    profile.read(paths[0])
    assert profile.getboolean("wireguard", "peer-routes")
    routes = profile[f"wireguard-peer.{hub_pub}"]["allowed-ips"].rstrip(";").split(";")
    configure(underlay, pi, "wg-netcup", profile["ipv4"]["address1"],
              client(profile["wireguard"]["private-key"], hub_pub, routes), routes)
    run("ip", "netns", "exec", pi, "nft", "-f", "-", input=network.render(json.loads(guard.read_text()), []))

    extra_peer = (EXAMPLES / "gateway-peer.conf.example").read_text().replace(
        "IPHONE_PUBLIC_KEY", phone_pub).replace("10.77.77.4/", PHONE + "/")
    configure(underlay, gateway, "wg0", "10.77.77.1/24",
              f"[Interface]\nPrivateKey = {hub_key}\nListenPort = 51820\n"
              f"[Peer]\nPublicKey = {pi_pub}\nAllowedIPs = 10.77.77.2/32\n"
              f"[Peer]\nPublicKey = {mac_pub}\nAllowedIPs = 10.77.77.3/32\n" + extra_peer)
    run("ip", "netns", "exec", gateway, "sysctl", "-qw", "net.ipv4.ip_forward=1")

    mac_routes = ["10.77.77.1/32", "10.77.77.2/32"]
    configure(underlay, mac, "wg0", "10.77.77.3/32", client(mac_key, hub_pub, mac_routes), mac_routes)
    phone_profile = tmp / "iphone.conf"
    phone_profile.write_text((EXAMPLES / "iphone.conf.example").read_text()
                             .replace("IPHONE_PRIVATE_KEY", phone_key).replace("NETCUP_PUBLIC_KEY", hub_pub)
                             .replace("NETCUP_PUBLIC_IPV4", "127.0.0.1").replace("10.77.77.4/", PHONE + "/"))
    phone_config = configparser.ConfigParser()
    phone_config.read(phone_profile)
    assert phone_config["Interface"]["DNS"] == "10.77.77.2"
    assert phone_config["Peer"]["AllowedIPs"] == "10.77.77.2/32"
    configure(underlay, phone, "wg0", phone_config["Interface"]["Address"],
              run("wg-quick", "strip", str(phone_profile)), [phone_config["Peer"]["AllowedIPs"]])

    ping(pi, "10.77.77.1")  # Introduce the roaming Pi to the gateway.
    ping(phone, "10.77.77.2")
    ping(pi, PHONE)  # Confirm the reverse path is reachable before enforcing the gateway policy.
    policy = (f"define iphone_ipv4 = {PHONE}\ntable inet netcup_test {{\nchain forward {{\n"
              "type filter hook forward priority 0; policy drop;\n"
              'iifname "wg0" oifname "wg0" ip saddr 10.77.77.3 ip daddr 10.77.77.2 accept\n'
              'iifname "wg0" oifname "wg0" ip saddr 10.77.77.2 ip daddr 10.77.77.3 ct state established accept\n'
              f'include "{EXAMPLES.resolve()}/forward.nft"\n}}\n}}\n')
    run("ip", "netns", "exec", gateway, "nft", "-f", "-", input=policy)
    ping(phone, "10.77.77.2")
    ping(mac, "10.77.77.2")
    ping(pi, PHONE, allowed=False)
    print("iPhone and Mac reach the Pi through Netcup. Established replies pass and fresh Pi-to-iPhone traffic is denied.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder, ExitStack() as cleanup:
        check(Path(folder), cleanup)
