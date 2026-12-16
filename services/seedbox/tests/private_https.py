"""Trust an ephemeral fixture certificate only. Never resolve a real dashboard address."""

import base64
import hashlib
import http.client
from pathlib import Path
import socket
import ssl
import subprocess


HOME = "homewherever.duckdns.org"
SEEDBOX = "seedbox." + HOME
MOUSEHOLE = "mousehole." + HOME
FIXTURES = Path(__file__).parent / "fixtures"


def prepare(directory, env):
    target = directory / "fixture-tls"
    target.mkdir(mode=0o700)
    env.update(ENTRYPOINT_LAN_IP="127.0.0.1", ENTRYPOINT_ACME_EMAIL="browser-fixture@example.invalid",
               HTTPS_FIXTURE_DIR=str(target))
    subprocess.run([
        "openssl", "req", "-newkey", "rsa:2048", "-nodes", "-x509", "-days", "1",
        "-subj", "/CN=" + HOME, "-addext", f"subjectAltName=DNS:{HOME},DNS:*.{HOME}",
        "-keyout", "private.key", "-out", "cert.pem",
    ], cwd=target, check=True, stderr=subprocess.PIPE)
    (target / "tls.yml").write_text(
        "tls:\n  certificates:\n    - certFile: /fixture-tls/cert.pem\n      keyFile: /fixture-tls/private.key\n")
    return str(FIXTURES / "https.yml")


def check_isolation(config):
    proxy = config["services"]["reverse-proxy"]
    assert all(port["host_ip"] == "127.0.0.1" for port in proxy["ports"])
    assert "DUCKDNS_TOKEN_FILE" not in proxy["environment"]
    assert not any("certresolver" in flag or "acme" in flag for flag in proxy["command"])
    assert {v["target"] for v in proxy["volumes"]} == {
        "/etc/traefik/dynamic/dynamic.yml", "/etc/traefik/dynamic/tls.yml", "/fixture-tls"}


class PrivateHTTPS:
    def __init__(self, address, env):
        host, port = address.split(":")
        assert host == "127.0.0.1"
        self.endpoint = (host, int(port))
        cert = Path(env["HTTPS_FIXTURE_DIR"]) / "cert.pem"
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.context.load_verify_locations(cafile=str(cert))
        public = subprocess.check_output(["openssl", "x509", "-in", str(cert), "-pubkey", "-noout"])
        der = subprocess.check_output(["openssl", "pkey", "-pubin", "-outform", "DER"], input=public)
        spki = base64.b64encode(hashlib.sha256(der).digest()).decode()
        rules = ", ".join(f"MAP {name}:443 {address}" for name in (HOME, SEEDBOX, MOUSEHOLE))
        self.browser_args = ["--no-proxy-server", "--host-resolver-rules=" + rules + ", MAP * ~NOTFOUND",
                             "--ignore-certificate-errors-spki-list=" + spki]

    def connection(self, host=SEEDBOX):
        # Preserve TLS SNI, certificate hostname checks and HTTP Host while
        # connecting exclusively to the disposable loopback port.
        client = http.client.HTTPSConnection(host, timeout=15, context=self.context)
        client._create_connection = lambda _, *a, **kw: socket.create_connection(self.endpoint, *a, **kw)
        return client
