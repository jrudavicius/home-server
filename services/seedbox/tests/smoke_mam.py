#!/usr/bin/env python3
"""Exercise the pinned updater, stock browser, private RPC and local tracker together."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import uuid

from playwright.sync_api import expect, sync_playwright
from torf import Torrent

from private_https import HOME, MOUSEHOLE, SEEDBOX, PrivateHTTPS, check_isolation, prepare


SERVICE = Path(__file__).resolve().parents[1]
FIXTURES = SERVICE / "tests/fixtures"
TRACKER = "http://tracker.fixture.test:8081"
OTHER = "http://unknown.fixture.test:8081"
USER = "owner-fixture"
PASSWORD_FILE = FIXTURES / "seedbox-access-password.txt"
PASSWORD = PASSWORD_FILE.read_text()


def until(check, description, seconds=45):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (ConnectionError, http.client.HTTPException):
            pass
        time.sleep(0.2)
    raise AssertionError("Timed out waiting for " + description)


def request(address, method, path, body=None, headers=None):
    if isinstance(address, PrivateHTTPS):
        conn = address.connection((headers or {}).get("Host", SEEDBOX))
    else:
        conn = http.client.HTTPConnection(address, timeout=15)
    try:
        conn.request(method, path, json.dumps(body) if body is not None else None,
                     {"Content-Type": "application/json", **(headers or {})})
        reply = conn.getresponse()
        return reply.status, dict((k.lower(), v) for k, v in reply.getheaders()), reply.read()
    finally:
        conn.close()


class Stack:
    def __init__(self, directory):
        self.dir = directory
        self.sync = directory / "sync"
        self.sync.mkdir(mode=0o777)
        self.sync.chmod(0o777)  # UID 1000 in the worker creates disposable barriers here.
        self.policy = directory / "tracker-policy.json"
        self.configure(True)
        for name, value in (("seed", "fixture-seed"), ("token", "fixture-token")):
            (directory / name).write_text(value)
        self.env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT") if k in os.environ}
        self.env.update(MAM_SECRET_PATH=str(directory), MAM_SYNC_DIR=str(self.sync),
                        TORRENT_CLIENT_USERNAME=USER, TORRENT_CLIENT_USER_PASSWORD_FILE=str(PASSWORD_FILE))
        self.command = ["docker", "compose", "-p", "mam-" + uuid.uuid4().hex[:12],
                        "--env-file", str(SERVICE / ".env.example"), "-f", str(SERVICE / "docker-compose.yml"),
                        "-f", str(FIXTURES / "mam.yml"), "-f", prepare(directory, self.env)]
        self.headers = {"Authorization": "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()}

    def configure(self, exclusive):
        self.policy.write_text(json.dumps({"tracker_hosts": ["tracker.fixture.test", "backup.fixture.test"], "exclusive_rpc": exclusive}))

    def compose(self, *args):
        return subprocess.check_output([*self.command, *args], env=self.env, text=True).strip()

    def start(self):
        check_isolation(json.loads(self.compose("config", "--format", "json")))
        for service, target in (("mousehole", "/var/lib/mousehole"), ("mam-recovery", "/var/lib/mam-recovery")):
            self.compose("run", "--rm", "--no-deps", "--user", "0:0", "--cap-add", "CHOWN", "--entrypoint", "sh", service,
                         "-ec", 'chmod 700 "$1" && chown 1000:1000 "$1"', "sh", target)
        self.compose("up", "-d", "fixture", "reverse-proxy", "landing-page", "torrent-client")
        self.address = PrivateHTTPS(self.compose("port", "reverse-proxy", "443"), self.env)
        self.api = self.compose("port", "fixture", "8081")
        self.compose("up", "-d", "mousehole", "mam-recovery")
        until(lambda: request(self.address, "POST", "/rpc")[0] == 401, "the owner login")
        assert self.rpc("session_get", {"fields": ["version"]})["version"].split()[0] == "4.1.4"

    def control(self, **settings):
        assert request(self.api, "POST", "/control", settings)[0] == 200

    def events(self, kind):
        return [r for r in json.loads(request(self.api, "GET", "/evidence")[2]) if r["kind"] == kind]

    def rpc(self, method, params):
        msg = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        status, headers, body = request(self.address, "POST", "/rpc", msg, self.headers)
        if status == 409:
            self.headers["X-Transmission-Session-Id"] = headers["x-transmission-session-id"]
            status, _, body = request(self.address, "POST", "/rpc", msg, self.headers)
        if status in (502, 503, 504):
            raise ConnectionError("The fixture daemon is restarting")
        assert status == 200, status
        return json.loads(body)["result"]

    def add(self, name, trackers, private=True, paused=False):
        content = self.dir / (name + ".bin")
        content.write_bytes(name.encode())
        torrent = Torrent(path=content, private=private, trackers=trackers)
        torrent.generate(threads=1)
        result = self.rpc("torrent_add", {"metainfo": base64.b64encode(torrent.dump()).decode(), "paused": paused})
        return result["torrent_added"]["hash_string"]

    def torrent(self, key):
        rows = self.rpc("torrent_get", {"ids": [key], "fields": ["status", "trackers", "tracker_stats"]})["torrents"]
        return rows[0] if rows else {}

    def requests(self):
        path = self.sync / "requests"
        return path.read_text().splitlines() if path.exists() else []

    def status(self):
        return request(self.address, "GET", "/mam/", headers=self.headers)[2].decode()


def updater_checks(s, page):
    until(lambda: s.events("contact") and "Authorization accepted" in s.status(), "first accepted contact")
    assert s.events("contact")[0]["rotated"] is False
    assert request(s.address, "GET", "/mam/")[0] == 401
    host = {"Host": MOUSEHOLE}
    assert request(s.address, "GET", "/state", headers=host)[0] == 401
    assert request(s.address, "POST", "/login", {"password": PASSWORD},
                {**host, "Origin": "http://elsewhere.test"})[0] == 403
    assert request(s.address, "GET", "/health", headers=host)[0] == 404
    assert request(s.address, "GET", "/metrics", headers=host)[0] == 404
    assert b"Mousehole" in request(s.address, "GET", "/web/", headers=host)[2]
    s.control(false200=True)
    until(lambda: "Authorization unconfirmed" in s.status(), "HTTP 200 with Success=false")
    page.goto("https://" + HOME)
    page.get_by_role("link", name="MaM authorization").click()
    expect(page.get_by_role("heading", name="Authorization unconfirmed")).to_be_visible()
    expect(page.get_by_text("Last contact")).to_be_visible()
    expect(page.get_by_text("Next scheduled contact", exact=True)).to_be_visible()
    expect(page.get_by_text("Check the last response", exact=False)).to_be_visible()
    expect(page.get_by_text("Authorization accepted")).to_have_count(0)
    expect(page.get_by_role("link", name="Manage Mousehole cookie")).to_have_attribute("href", "https://" + MOUSEHOLE + "/web/")
    s.control(false200=False, exit="192.0.2.2")
    until(lambda: "Authorization throttled" in s.status(), "server-owned IP-change cooldown")
    before = len(s.events("contact"))
    s.compose("up", "-d", "--force-recreate", "mousehole")
    until(lambda: len(s.events("contact")) >= before + 2, "startup and automatic retry")
    retried = s.events("contact")[before:]
    assert all(r["rotated"] and r["status"] == 429 and not r["success"] for r in retried)
    assert retried[-1]["at"] - retried[0]["at"] >= 2
    assert s.compose("exec", "-T", "mousehole", "sh", "-ec",
                     "stat -c '%a' /var/lib/mousehole /var/lib/mousehole/*.json").splitlines() == ["700", "600"]
    s.control(advance=3601)
    until(lambda: "Authorization accepted" in s.status(), "accepted change after the server hour")
    page.reload()
    expect(page.get_by_role("heading", name="Authorization accepted")).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/web/") and r.status == 200):
        page.get_by_role("link", name="Manage Mousehole cookie").click()
    expect(page).to_have_url("https://" + MOUSEHOLE + "/web/")
    page.wait_for_function("Array.from(document.styleSheets).some(s => s.href?.startsWith(location.origin + '/') && s.cssRules.length)")
    page.get_by_label("Password").fill(PASSWORD)
    with page.expect_response(lambda r: r.url.endswith("/state") and r.status == 200):
        page.get_by_role("button", name="Log in").click()
    for service in ("mousehole", "torrent-client"):
        container = s.compose("ps", "-q", service)
        config = json.loads(subprocess.check_output(["docker", "inspect", container]))[0]
        vpn = next(n for name, n in config["NetworkSettings"]["Networks"].items() if name.endswith("_seedbox_vpn"))
        route = s.compose("exec", "-T", service, "ip", "-4", "route", "show", "default")
        assert "via " + vpn["Gateway"] in route, route
        assert s.compose("exec", "-T", service, "cat", "/proc/sys/net/ipv6/conf/all/disable_ipv6") == "1"
        if service == "mousehole":
            assert s.events("contact")[-1]["source"] == vpn["IPAddress"]
    # Exercise the actual v0.6.0 response parser, then read the same cached verdict
    # as the owner. Match a new contact for each fault so an older error cannot pass.
    def state():
        status, _, body = request(s.address, "GET", "/state", headers={**host, "Authorization": "Bearer fixture-token"})
        assert status == 200
        return json.loads(body)["lastMamContact"]
    for fault, text in (
        ([403, False, "Invalid Session - ASN Mismatch"], "add its ASN"),
        ([403, False, "Invalid Session - IP Mismatch"], "ASN locking"),
        ([403, False, "Invalid Session - Invalid Cookie"], "Replace the invalid cookie"),
        ([403, False, "Invalid Session"], "revoked"),
        ([403, False, "Incorrect Session Type - Not Allowed This Function"], "Enable Allow Session"),
        ([403, False, "Incorrect Session Type - Non-API Session"], "replace the browser cookie"),
        ([500, False, "unexpected"], "Authorization unconfirmed"),
        ([200, True, "Invalid Session"], "Authorization unconfirmed"),
        ("malformed", "protected connection"), ("unreachable", "protected connection"), ("timeout", "protected connection"),
    ):
        before_contact = state()["at"]
        s.control(fault=fault)
        until(lambda: (c if (c := state())["at"] != before_contact and
                               (c.get("ipUpdate", {}).get("msg") == fault[2] if isinstance(fault, list)
                                else c.get("reached") is False) else None), "fixture response")
        if fault == "timeout":
            until(lambda: state().get("error", {}).get("type") == "timeout-error", "ten-second timeout")
        until(lambda: text in s.status(), "owner repair verdict")
    s.control(fault=None)
    until(lambda: "Authorization accepted" in s.status(), "repaired fixture")
    print("Validated authenticated browser verdicts, owner repair, real rotated-cookie restart, server cooldown and protected bridge routes.", flush=True)


def reject_pending(s, page, keys):
    # The worker has just reconciled three real timeouts with an open native
    # gate. Stop the first candidate after selection but before authorization.
    assert "Waiting for permitted reannounce (3)" in s.status()
    first = min(keys[name] for name in ("gap", "edited", "guarded"))
    selected = s.sync / "selected"
    arrived = s.sync / "selected-arrived"
    selected.write_text(first)
    before = s.requests()
    s.configure(True)
    until(arrived.exists, "a pending recovery candidate")
    s.control(false200=True)

    def rejected():
        headers = {"Host": MOUSEHOLE, "Authorization": "Bearer fixture-token"}
        status, _, body = request(s.address, "GET", "/state", headers=headers)
        assert status == 200
        update = json.loads(body)["lastMamContact"]["ipUpdate"]
        return update["httpStatus"] == 200 and update["success"] is False

    until(rejected, "cached HTTP 200 rejection before dispatch")
    stats = s.torrent(first)["tracker_stats"][0]
    assert stats["last_announce_timed_out"] and stats["next_announce_time"] > time.time()
    selected.unlink()
    until(lambda: "Recovery waits for accepted authorization" in s.status(), "rejection of pending work")
    page.goto("https://" + SEEDBOX + "/mam/")
    expect(page.get_by_role("heading", name="Authorization unconfirmed")).to_be_visible()
    expect(page.get_by_text("Authorization accepted")).to_have_count(0)
    assert "Waiting for permitted reannounce" not in s.status()
    assert s.requests() == before
    arrived.unlink()
    print("HTTP 200 rejection withheld pending work with an open native gate.", flush=True)
    # Re-arm the same eligible requests for the positive control and edit races.
    s.configure(False)
    s.control(false200=False)
    until(lambda: "Native retries only" in s.status(), "repaired authorization with dispatch suspended")
    assert s.requests() == before


def recovery_checks(s, page):
    names = ("gap", "edited", "guarded", "delay", "healthy", "newer")
    s.control(**dict.fromkeys(names, "short"))
    s.rpc("session_set", {"download_queue_enabled": False})
    keys = {n: s.add(n, [[f"{TRACKER}/{n}/announce"]], private=(n != "edited")) for n in names}
    keys["paused"] = s.add("paused", [[TRACKER + "/paused/announce"]], paused=True)
    keys["unknown"] = s.add("unknown", [[OTHER + "/unknown/announce"]])
    keys["mixed"] = s.add("mixed", [[TRACKER + "/mixed/announce", OTHER + "/mixed/announce"]])
    keys["multiple"] = s.add("multiple", [[TRACKER + "/multiple/announce"], ["http://backup.fixture.test:8081/second/announce"]])
    s.rpc("session_set", {"download_queue_enabled": True, "download_queue_size": 1})
    keys["queued"] = s.add("queued", [[TRACKER + "/queued/announce"]])
    until(lambda: all(s.events(n) for n in names) and s.torrent(keys["queued"])["status"] == 3,
          "running announces and queued control")
    until(lambda: "Subsequent tracker announce succeeded" in s.status(), "durable successful baseline")
    time.sleep(1)  # Give every just-added row a full inventory poll.
    s.compose("stop", "mam-recovery")
    s.control(false200=True, gap="warm", edited="warm", guarded="warm", delay="failure", newer="warm", healthy="success")
    until(lambda: all(any(e["mode"] == "warm" for e in s.events(n)) for n in ("gap", "edited", "guarded", "newer")),
          "failed announces while coordinator is offline")
    until(lambda: not s.events("contact")[-1]["success"], "same-exit rejection while offline")
    s.control(false200=False, gap="timeout", edited="timeout", guarded="timeout", newer="success")
    def timed_out(name):
        stats = s.torrent(keys[name])["tracker_stats"][0]
        return stats if stats["last_announce_timed_out"] and stats["next_announce_time"] > time.time() else None
    samples = until(lambda: (rows if all(rows := [timed_out(n) for n in ("gap", "edited", "guarded")]) else None),
                    "three completed transport timeouts on the pinned daemon", 100)
    assert s.torrent(keys["newer"])["tracker_stats"][0]["last_announce_succeeded"]
    assert s.events("contact")[-1]["success"]
    # The prior tracker error reset the tier to its 120s default manual minimum.
    before = len(s.events("gap"))
    s.rpc("torrent_reannounce", {"ids": [keys["gap"]]})
    assert s.torrent(keys["gap"])["tracker_stats"][0]["next_announce_time"] == samples[0]["next_announce_time"]
    assert len(s.events("gap")) == before
    s.control(gap="success", guarded="success", edited="success")
    until(lambda: time.time() >= max(r["last_announce_time"] for r in samples) + 122, "native manual gate", 130)
    delay_count = len(s.events("delay"))
    assert delay_count and s.torrent(keys["delay"])["tracker_stats"][0]["next_announce_time"] > time.time()
    delay_stats = s.torrent(keys["delay"])["tracker_stats"][0]
    assert delay_stats["next_announce_time"] - delay_stats["last_announce_time"] >= 600
    assert time.time() > delay_stats["last_announce_time"] + 2
    # With a declared bypass, even an outstanding, provably client-only wait stays native.
    s.configure(False)
    s.compose("start", "mam-recovery")
    until(lambda: "Native retries only" in s.status(), "uncoordinated writer fallback")
    assert not s.requests()
    reject_pending(s, page, keys)
    (s.sync / "selected").write_text(keys["edited"])
    (s.sync / "guarded").write_text(keys["guarded"])
    # Hold the edit-after-selection and edit-during-dispatch races independently.
    page.goto("https://" + SEEDBOX + "/web/")
    s.configure(True)
    with ThreadPoolExecutor() as pool:
        def edit_during_dispatch():
            until(lambda: (s.sync / "guarded-arrived").exists(), "guarded dispatch")
            target = f"{TRACKER}/guarded/announce\n\n{OTHER}/added/announce"
            return s.rpc("torrent_set", {"ids": [keys["guarded"]], "tracker_list": target})
        edit = pool.submit(edit_during_dispatch)
        while not (s.sync / "selected-arrived").exists():
            if (s.sync / "guarded-arrived").exists() and (s.sync / "guarded").exists():
                time.sleep(0.5)
                assert not edit.done()
                (s.sync / "guarded").unlink()
            until(lambda: any((s.sync / (n + "-arrived")).exists() for n in ("selected", "guarded")),
                  "a final-check barrier")
        # The stock 4.1.4 UI edits default tiers for public torrents in Preferences.
        # Only the 'edited' fixture is public. Read both tier lists on the actual daemon.
        page.get_by_role("button", name="Show sidebar menu").click()
        page.locator('[data-action="show-preferences-dialog"]').click()
        page.get_by_text("Network", exact=True).click()
        with page.expect_response(lambda r: r.url.endswith("/rpc") and r.request.post_data_json.get("method") == "session_set"):
            page.locator("#default-trackers").fill(OTHER + "/ui-added/announce")
            page.locator("#default-trackers").press("Tab")
        until(lambda: len(s.torrent(keys["edited"])["tracker_stats"]) == 2, "stock UI second tier")
        added_before = len(s.events("ui-added"))
        (s.sync / "selected").unlink()
        if (s.sync / "guarded").exists():
            until(lambda: (s.sync / "guarded-arrived").exists(), "edit arriving during dispatch")
            time.sleep(0.5)
            assert not edit.done()
            (s.sync / "guarded").unlink()
        edit.result(timeout=10)
    until(lambda: len(s.events("gap")) == before + 1 and
          s.torrent(keys["gap"])["tracker_stats"][0]["last_announce_succeeded"], "permitted early tracker success")
    client_id = s.compose("ps", "-q", "torrent-client")
    networks = json.loads(subprocess.check_output(["docker", "inspect", client_id]))[0]["NetworkSettings"]["Networks"]
    client_vpn = next(net["IPAddress"] for name, net in networks.items() if name.endswith("_seedbox_vpn"))
    assert s.events("gap")[-1]["source"] == client_vpn
    assert s.events("gap")[-1]["at"] < samples[0]["next_announce_time"]
    assert s.requests().count(keys["gap"]) == 1
    assert set(s.requests()) == {keys["gap"], keys["guarded"]}
    assert len(s.torrent(keys["guarded"])["trackers"]) == 2
    assert len(s.events("ui-added")) == added_before
    assert len(s.events("delay")) == delay_count and s.events("delay")[-1]["mode"] == "failure"
    assert s.torrent(keys["paused"])["status"] == 0 and s.torrent(keys["queued"])["status"] == 3
    # The tracker completes independently of the worker's next inventory.
    # Require the owner view to confirm this torrent before restarting it.
    expected = f"Subsequent tracker announce succeeded for <code>{keys['gap'][:12]}</code>"
    until(lambda: expected in s.status(), "the recovered torrent on the owner status page", 15)
    issued = s.requests()
    s.compose("restart", "mam-recovery")
    until(lambda: "Authorization accepted" in s.status() and "Monitoring" in s.status(), "second startup reconciliation")
    assert s.requests() == issued
    daemon_id = s.compose("exec", "-T", "mam-recovery", "cat", "/run/seedbox-rpc/daemon-id")
    s.compose("restart", "torrent-client")
    until(lambda: s.torrent(keys["paused"]).get("status") == 0, "daemon restart")
    assert s.compose("exec", "-T", "mam-recovery", "cat", "/run/seedbox-rpc/daemon-id") != daemon_id
    time.sleep(3)
    assert s.requests() == issued
    # Rotate only the existing client username. The running worker must pick
    # it up for both status authentication and subsequent RPC requests.
    old_headers = s.headers
    rotated = "rotated-owner-fixture"
    s.env["TORRENT_CLIENT_USERNAME"] = rotated
    s.compose("up", "-d", "--force-recreate", "torrent-client")
    s.headers = {"Authorization": "Basic " + base64.b64encode(f"{rotated}:{PASSWORD}".encode()).decode()}
    until(lambda: s.torrent(keys["paused"]).get("status") == 0, "rotated daemon login")
    until(lambda: "Authorization accepted" in s.status(), "rotated status login")
    assert request(s.address, "GET", "/mam/", headers=old_headers)[0] == 401
    assert s.compose("exec", "-T", "mam-recovery", "stat", "-c", "%a", "/run/seedbox-rpc/owner-username") == "400"
    s.compose("restart", "mam-recovery")
    until(lambda: "Monitoring" in s.status(), "worker RPC after owner rotation")
    assert s.requests() == issued
    logs = s.compose("logs", "mam-recovery")
    assert "add its ASN" in logs and "revoked dedicated API session cookie" in logs
    for secret in (USER, rotated, "fixture-seed", "fixture-rotated", PASSWORD, "fixture-token", "/announce"):
        assert secret not in logs
    print("Verified same-address gap recovery, restarts, login rotation, tracker wait, native gate, stock UI edit ordering and explicit hashes.", flush=True)


def main():
    with tempfile.TemporaryDirectory() as directory, ExitStack() as cleanup:
        s = Stack(Path(directory))
        cleanup.callback(s.compose, "down", "--volumes", "--remove-orphans")
        s.start()
        with sync_playwright() as pw, pw.chromium.launch(channel="chrome", args=s.address.browser_args) as browser:
            page = browser.new_page(http_credentials={"username": USER, "password": PASSWORD})
            updater_checks(s, page)
            recovery_checks(s, page)


if __name__ == "__main__":
    main()
