#!/usr/bin/env python3
"""Exercise a fresh Seedbox through its production proxy and stock torrent client UI."""

import base64
from contextlib import ExitStack, closing
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import tomllib
import uuid

from playwright.sync_api import expect, sync_playwright
from torf import Torrent

from private_https import HOME, MOUSEHOLE, SEEDBOX, PrivateHTTPS, check_isolation, prepare


SERVICE = Path(__file__).resolve().parents[1]
ROOT = SERVICE.parents[1]
FIXTURES = SERVICE / "tests/fixtures"
BLOCKED_HOST = "blocked-seedbox.test"


def read_list(address, headers, path):
    fields = ["hash_string", "name", "total_size", "status", "upload_ratio"]
    request = {"jsonrpc": "2.0", "id": 1, "method": "torrent_get", "params": {"fields": fields}}
    connection = address.connection()
    try:
        connection.request("POST", path, json.dumps(request),
                           {"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        return response.status, response.getheader("X-Transmission-Session-Id"), response.read()
    finally:
        connection.close()


def authenticated_list(address, headers, path="/rpc"):
    status, session, body = read_list(address, headers, path)
    if status == 409 and session:
        headers["X-Transmission-Session-Id"] = session
        status, _, body = read_list(address, headers, path)
    if status != 200:
        raise AssertionError(f"Authenticated torrent-list request returned {status}, expected 200")
    reply = json.loads(body)
    if reply.get("id") != 1 or not isinstance(reply.get("result", {}).get("torrents"), list):
        raise AssertionError(f"Expected a torrent list, received {reply!r}")
    return reply["result"]["torrents"]


def check_upload(address, username, password, headers, plex_address):
    # This private, single-piece torrent has no peers. Its loopback tracker
    # deliberately refuses the announce, giving the inspector a real result to show.
    tracker = "http://127.0.0.1:1/announce"
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as playwright:
        content = Path(directory) / "owner-upload.txt"
        content.write_bytes(uuid.uuid4().bytes)
        torrent = Torrent(path=content, trackers=[tracker], private=True)
        torrent.generate(threads=1)
        torrent_path = content.with_suffix(".torrent")
        torrent.write(torrent_path)

        with playwright.chromium.launch(channel="chrome", args=address.browser_args) as browser:
            page = browser.new_page(http_credentials={"username": username, "password": password},
                                    locale="en-US")

            base = "https://" + SEEDBOX
            page.goto("https://" + HOME)
            card = page.get_by_role("link", name=re.compile("Seedbox"))
            expect(card).to_have_attribute("href", base + "/")
            expect(page.get_by_role("link", name="MaM authorization")).to_have_attribute("href", base + "/mam/")
            other_cards = {"Control plane": f"http://{HOME}:9120/",
                           "Streaming server": f"http://{HOME}:{plex_address.split(':')[1]}/web",
                           "Reverse proxy": f"http://{HOME}/dashboard/", "Log dashboard": f"http://{HOME}:3000/"}
            for name, url in other_cards.items():
                expect(page.get_by_role("link", name=re.compile(name))).to_have_attribute("href", url)

            requests, assets = [], []
            page.on("request", lambda req: requests.append(req.url))

            def asset(response):
                kind = response.request.resource_type
                if kind in ("script", "stylesheet", "image", "font"):
                    assets.append((kind, response.status, response.headers.get("content-type", "")))

            page.on("response", asset)

            def rpc_reply(response, method):
                return (response.url == base + "/rpc" and response.status == 200
                        and response.request.post_data_json.get("method") == method)

            with page.expect_response(lambda r: rpc_reply(r, "session_get")) as session:
                card.click()
            version = session.value.json()["result"]["version"]
            if version.split()[0] != "4.1.4":
                raise AssertionError(f"Expected the pinned Transmission 4.1.4, received {version}")
            expect(page).to_have_url(base + "/web/")
            page.wait_for_load_state("networkidle")  # Finish first-load RPCs before observing the reload.
            with page.expect_response(lambda r: rpc_reply(r, "torrent_get")) as refreshed:
                page.reload()
            assert isinstance(refreshed.value.json()["result"]["torrents"], list)
            expect(page).to_have_url(base + "/web/")
            assert authenticated_list(address, headers) == []

            page.get_by_role("button", name="Open torrent").click()
            dialog = page.get_by_role("dialog")
            dialog.get_by_label("Please select torrent files to add:").set_input_files(torrent_path)
            dialog.get_by_label("Start when added").check()
            dialog.get_by_role("button", name="Add", exact=True).click()
            page.locator("#torrent-list").get_by_text(content.name, exact=True).click()
            page.get_by_role("button", name="Toggle inspector").click()

            info = page.locator(".inspector-info-page")
            expect(info.locator('label:text-is("Hash:") + span')).to_have_text(torrent.infohash, timeout=15_000)
            size = re.compile(rf"^{torrent.size}\s*(?:B|bytes?)\b", re.IGNORECASE)
            expect(info.locator('label:text-is("Size:") + span')).to_have_text(size)
            expect(info.locator('label:text-is("State:") + span')).to_have_text("Downloading", timeout=15_000)
            expect(info.locator('label:text-is("Uploaded:") + span')).to_contain_text("(Ratio: 0.0)")
            page.get_by_role("button", name="Tiers", exact=True).click()
            tier = page.locator(".tier-list-row").filter(has=page.get_by_title(tracker, exact=True))
            expect(tier.locator(".tier-announce")).to_contain_text("Announce error:", timeout=30_000)
            expect(page).to_have_url(base + "/web/")
            assert all(url.startswith(base + "/") for url in requests if url.startswith("http")), requests
            assert all(200 <= status < 400 for _, status, _ in assets), assets
            assert any(k == "script" and "javascript" in mime for k, _, mime in assets), assets
            assert any(k == "stylesheet" and "text/css" in mime for k, _, mime in assets), assets

        torrents = authenticated_list(address, headers)
        expected = {"hash_string": torrent.infohash, "name": content.name, "total_size": torrent.size,
                    "status": 4, "upload_ratio": 0}  # Transmission status 4 is downloading.
        if not any(expected.items() <= row.items() for row in torrents):
            raise AssertionError(f"Missing uploaded torrent {expected!r} in authenticated list {torrents!r}")
        print(f"Stock Transmission {version} uploaded {content.name} ({torrent.infohash}). "
              "Inspector size, ratio, downloading state, tracker and announce result verified.")


def check_owner_login(address, username, password, completed_hash=None):
    path = "/rpc"
    headers = {}
    for _ in range(60):
        try:
            status, _, _ = read_list(address, headers, path)
        except OSError:
            pass  # The proxy may still be starting.
        else:
            if status == 401:
                break
            if status not in (404, 502, 503, 504):
                raise AssertionError(f"Anonymous torrent-list request returned {status}, expected 401")
        time.sleep(1)
    else:
        raise AssertionError(f"The torrent client did not return its authentication challenge at {address}{path}")

    credentials = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    headers["Authorization"] = f"Basic {credentials}"
    torrents = authenticated_list(address, headers, path)
    if completed_hash is None:
        assert torrents == [], torrents
    else:
        assert any(row["hash_string"] == completed_hash and row["status"] == 6 for row in torrents), torrents
    print(f"Owner login at {address}{path} returned the expected torrent list.")
    return headers


def check_access(address, username, password, plex_address, plaintext):
    headers = check_owner_login(address, username, password)
    connection = address.connection()
    try:
        connection.request("GET", "/web/")
        challenge = connection.getresponse()
        assert challenge.status == 401 and challenge.getheader("WWW-Authenticate", "").startswith("Basic ")
        challenge.read()
    finally:
        connection.close()

    check_upload(address, username, password, headers, plex_address)
    check_blocked_routes(address, headers, plaintext)


def assert_denied(conn, host, paths, headers):
    # Use synthetic valid credentials and do not follow redirects.
    for path in paths:
        conn.request("POST" if path.endswith("rpc") else "GET", path, headers={**headers, "Host": host})
        response = conn.getresponse()
        response.read()
        assert response.status == 404 and response.getheader("Location") is None, (host, path, response.status)


def check_blocked_seedbox(address, headers):
    # A proxy still loading its routers could return 404 for every request.
    for _ in range(60):
        try:
            with closing(address.connection(HOME)) as conn:
                conn.request("GET", "/")
                response = conn.getresponse()
                if response.status == 200 and b"MaM authorization" in response.read():
                    break
        except (OSError, http.client.HTTPException):
            pass
        time.sleep(0.5)
    else:
        raise AssertionError("The landing page never loaded after changing the blocked hostname")

    with closing(address.connection(SEEDBOX)) as conn:
        assert_denied(conn, SEEDBOX, ("/", "/web", "/web/", "/rpc", "/mam/"), headers)


def check_blocked_routes(address, headers, plaintext):
    retired = ("/transmission/", "/transmission/web/", "/transmission/rpc",
               "/seedbox/", "/seedbox/web/", "/seedbox/rpc", "/seedbox/mam/")
    private = ("/web/", "/rpc", "/mam/", "/state", "/cookie")
    for host, paths in (
        (SEEDBOX, (*retired, "/state", "/cookie", "/dashboard/", "/api/overview")),
        (HOME, (*retired, *private, "/dashboard/")),
        (MOUSEHOLE, (*retired, "/rpc", "/mam/")),
        ("drive." + HOME, ("/", *private)),
        ("unknown." + HOME, ("/", *private)),
    ):
        with closing(address.connection(host)) as conn:
            assert_denied(conn, host, paths, headers)

    with closing(http.client.HTTPConnection(plaintext, timeout=5)) as conn:
        # Old LAN and Netcup bookmarks change the Host header only. Stay on loopback.
        bookmarks = (HOME, "192.168.9.8", "10.77.77.2", plaintext)
        for host in bookmarks:
            assert_denied(conn, host, (*retired, *private), headers)
        for host in (SEEDBOX, MOUSEHOLE, "mousehole.home.arpa", "transmission.home.arpa", BLOCKED_HOST):
            assert_denied(conn, host, ("/", *retired, *private), headers)

        for host in bookmarks:
            conn.request("GET", "/", headers={"Host": host})
            response = conn.getresponse()
            response.read()
            assert response.status in (301, 302) and response.getheader("Location") == f"https://{HOME}/", host
        conn.request("GET", "/dashboard/")
        response = conn.getresponse()
        assert response.status == 200 and b"Traefik" in response.read()


def seed(compose, env, name):
    with (FIXTURES / "seedbox-seeding.py").open() as checks:
        subprocess.run([*compose, "exec", "-T", "torrent-client", "python3", "-", name],
                       stdin=checks, env=env, check=True)


def completed_state(compose, env, password, expected_port):
    client = [*compose, "exec", "-T", "-e", f"TR_AUTH={env['TORRENT_CLIENT_USERNAME']}:{password}", "torrent-client"]
    for _ in range(60):
        info = subprocess.run([*client, "transmission-remote", "127.0.0.1:9091", "--authenv",
                               "--json", "--torrent", "all", "--info"], capture_output=True, env=env)
        if info.returncode == 0:
            rows = json.loads(info.stdout)["result"]["torrents"]
            for row in rows:
                if row["name"] == "seed-in-place" and row["status"] == 6 and row["percent_done"] == 1:
                    session = subprocess.check_output([*client, "transmission-remote", "127.0.0.1:9091",
                        "--authenv", "--json", "--session-info"], env=env)
                    assert json.loads(session)["result"]["peer_port"] == expected_port
                    hashes = subprocess.check_output([*client, "sha256sum",
                        "/downloads/complete/seed-in-place/first",
                        "/downloads/complete/seed-in-place/second"], env=env)
                    return row["hash_string"], hashes
        time.sleep(1)
    raise AssertionError("The completed torrent did not resume seeding")


def main():
    project = "seedbox-access-" + uuid.uuid4().hex[:12]
    secret = FIXTURES / "seedbox-access-password.txt"
    password = secret.read_text()
    env = {key: value for key, value in os.environ.items()
           if key in ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT")}
    env.update(TORRENT_CLIENT_USERNAME=project, TORRENT_CLIENT_USER_PASSWORD_FILE=str(secret),
               ENTRYPOINT_BLOCKED_HOST=BLOCKED_HOST, SEEDBOX_TEST_ID=project)

    def run(*command):
        return subprocess.check_output(command, env=env, text=True).strip()

    def compose(directory, name, files):
        command = ["docker", "compose", "-p", name, "--env-file", str(directory / ".env.example")]
        for path in files:
            command.extend(["-f", str(directory / path)])
        return command

    stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
    stack = next(s["config"] for s in stacks if s["name"] == "seedbox")
    client = compose(ROOT / stack["run_directory"], project, stack["file_paths"])
    service = json.loads(run(*client, "config", "--format", "json"))["services"]["torrent-client"]
    env["SEEDBOX_BACKEND_ALIAS"] = service["container_name"]
    client += ["-f", str(FIXTURES / "seedbox-access.yml")]
    media = compose(ROOT / "stacks/media", project + "-media", ["docker-compose.yml"])
    media += ["-f", str(FIXTURES / "media.yml")]

    with ExitStack() as cleanup:
        folder = Path(cleanup.enter_context(tempfile.TemporaryDirectory()))
        client += ["-f", prepare(folder, env)]
        check_isolation(json.loads(run(*client, "config", "--format", "json")))
        # Tear down the proxy before the media project removes its shared bridge.
        for command in (media, client):
            cleanup.callback(run, *command, "down", "--volumes", "--remove-orphans")
        run(*media, "up", "-d", "--wait", "--wait-timeout", "120")
        plex_address = run(*media, "port", "streaming-server", "32400")
        plex_id = run(*media, "ps", "-q", "streaming-server")
        env["PLEX_PORT"] = plex_address.split(":")[1]

        def check_plex():
            assert run(*media, "ps", "--status", "running", "-q", "streaming-server") == plex_id
            connection = http.client.HTTPConnection(plex_address, timeout=5)
            try:
                connection.request("GET", "/identity")
                response = connection.getresponse()
                assert response.status == 200 and b"machineIdentifier" in response.read()
            finally:
                connection.close()

        check_plex()
        run(*client, "up", "-d", "--wait", "--wait-timeout", "60", "reverse-proxy")
        plaintext = run(*client, "port", "reverse-proxy", "80")
        address = PrivateHTTPS(run(*client, "port", "reverse-proxy", "443"), env)
        run(*client, "up", "-d", "--wait", "--wait-timeout", "60", "landing-page", "torrent-client")
        check_access(address, project, password, plex_address, plaintext)
        client_id = run(*client, "ps", "-q", "torrent-client")
        ports = json.loads(run("docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", client_id))
        assert not any(ports.values()), ports
        # Probe the disposable proxy even if the test host already uses port 9091.
        direct = subprocess.run([*client, "exec", "-T", "torrent-client", "curl", "--silent",
                                 "--noproxy", "*", "--max-time", "5", "http://reverse-proxy:9091/"],
                                env=env, stdout=subprocess.DEVNULL)
        assert direct.returncode == 7, f"Expected port 9091 to refuse connections, got {direct.returncode}"

        seed(client, env, "seed-in-place")
        networks = json.loads(run("docker", "inspect", "-f", "{{json .NetworkSettings.Networks}}", client_id))
        vpn_ip = networks[project + "_seedbox_vpn"]["IPAddress"]
        with (FIXTURES / "peer-bindings.py").open() as checks:
            subprocess.run(["docker", "exec", "-i", client_id, "python3", "-", vpn_ip],
                           stdin=checks, env=env, check=True)
        allocated_port = 45123
        run("docker", "exec", client_id, "python3", "/seedbox/sync-peer-port.py", str(allocated_port), vpn_ip)
        before = completed_state(client, env, password, allocated_port)
        check_plex()
        run(*client, "stop", "torrent-client")
        check_plex()
        run(*client, "up", "-d", "--wait", "--no-deps", "torrent-client")
        assert completed_state(client, env, password, allocated_port) == before
        headers = check_owner_login(address, project, password, before[0])
        check_blocked_routes(address, headers, plaintext)
        check_plex()
        # This exact origin and login just succeeded. Only the proxy policy changes.
        env["ENTRYPOINT_BLOCKED_HOST"] = SEEDBOX
        run(*client, "up", "-d", "--no-deps", "--wait", "--wait-timeout", "60", "reverse-proxy")
        check_blocked_seedbox(PrivateHTTPS(run(*client, "port", "reverse-proxy", "443"), env), headers)
        print("Fresh authenticated browser upload and inspection passed. Completed files kept seeding "
              "with matching checksums after restart; Plex stayed available independently.")


if __name__ == "__main__":
    main()
