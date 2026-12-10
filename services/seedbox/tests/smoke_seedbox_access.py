#!/usr/bin/env python3
"""Exercise the owner's stock torrent client web interface through the production proxy."""

import argparse
import base64
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
import tomllib
import uuid

from playwright.sync_api import expect, sync_playwright
from torf import Torrent


SERVICE = Path(__file__).resolve().parents[1]
ROOT = SERVICE.parents[1]
FIXTURES = SERVICE / "tests/fixtures"
LEGACY_HOST = "old-torrents.test"


def read_list(address, headers, path):
    fields = ["hash_string", "name", "total_size", "status", "upload_ratio"]
    request = {"jsonrpc": "2.0", "id": 1, "method": "torrent_get", "params": {"fields": fields}}
    connection = http.client.HTTPConnection(address, timeout=5)
    try:
        connection.request("POST", path, json.dumps(request),
                           {"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        return response.status, response.getheader("X-Transmission-Session-Id"), response.read()
    finally:
        connection.close()


def authenticated_list(address, headers, path="/seedbox/rpc"):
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

        with playwright.chromium.launch(channel="chrome") as browser:
            page = browser.new_page(http_credentials={"username": username, "password": password},
                                    locale="en-US")

            base = f"http://{address}"
            page.goto(base)
            card = page.get_by_role("link", name=re.compile("Seedbox"))
            expect(card).to_have_attribute("href", "/seedbox/")
            host = address.split(":")[0]
            other_cards = {"Control plane": f"http://{host}:9120/", "Streaming server": f"http://{plex_address}/web",
                           "Reverse proxy": base + "/dashboard/", "Log dashboard": f"http://{host}:3000/"}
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
                return (response.url == base + "/seedbox/rpc" and response.status == 200
                        and response.request.post_data_json.get("method") == method)

            with page.expect_response(lambda r: rpc_reply(r, "session_get")) as session:
                card.click()
            version = session.value.json()["result"]["version"]
            if version.split()[0] != "4.1.4":
                raise AssertionError(f"Expected the pinned Transmission 4.1.4, received {version}")
            expect(page).to_have_url(base + "/seedbox/web/")
            with page.expect_response(lambda r: rpc_reply(r, "torrent_get")) as refreshed:
                page.reload()
            assert isinstance(refreshed.value.json()["result"]["torrents"], list)
            expect(page).to_have_url(base + "/seedbox/web/")
            expect(page.locator("#torrent-list").get_by_text("retained-from-media", exact=True)).to_be_visible()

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
            expect(page).to_have_url(base + "/seedbox/web/")
            assert all(url.startswith(base + "/seedbox/") for url in requests if url.startswith("http")), requests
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


def check_owner_login(address, username, password, retained_hash, path="/seedbox/rpc", host=None):
    headers = {"Host": host} if host else {}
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
        raise AssertionError(f"The torrent client did not return its authentication challenge at {host or address}{path}")

    credentials = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    headers["Authorization"] = f"Basic {credentials}"
    torrents = authenticated_list(address, headers, path)
    assert any(row["hash_string"] == retained_hash and row["status"] == 6 for row in torrents), torrents
    print(f"Owner login at {host or address}{path} returned the retained, seeding torrent.")
    return headers


def check_access(address, username, password, plex_address, retained_hash):
    headers = check_owner_login(address, username, password, retained_hash)
    connection = http.client.HTTPConnection(address, timeout=5)
    try:
        connection.request("GET", "/seedbox/web/")
        challenge = connection.getresponse()
        assert challenge.status == 401 and challenge.getheader("WWW-Authenticate", "").startswith("Basic ")
        challenge.read()
    finally:
        connection.close()

    check_upload(address, username, password, headers, plex_address)
    check_retired_routes(address, headers)


def check_retired_routes(address, headers):
    # Try old bookmarks with valid owner credentials and session ID, without following redirects.
    old_paths = ("/transmission/", "/transmission/web/", "/transmission/rpc")
    retired_host_paths = ("/", *old_paths, "/seedbox/", "/seedbox/web/", "/seedbox/rpc")
    connection = http.client.HTTPConnection(address, timeout=5)
    try:
        for host, paths in (
            (address, old_paths),
            ("transmission.home.arpa", retired_host_paths),
            (LEGACY_HOST, retired_host_paths),
        ):
            for path in paths:
                auth = {**headers, "Host": host}
                if path.endswith("rpc"):
                    body = {"jsonrpc": "2.0", "id": 1, "method": "torrent_get", "params": {"fields": ["name"]}}
                    connection.request("POST", path, json.dumps(body), {**auth, "Content-Type": "application/json"})
                else:
                    connection.request("GET", path, headers=auth)
                response = connection.getresponse()
                response.read()
                assert response.status in (404, 405) and not response.getheader("Location"), (host, path, response.status)
        connection.request("GET", "/dashboard/")
        response = connection.getresponse()
        assert response.status == 200 and b"Traefik" in response.read()
    finally:
        connection.close()


def seed(compose, env, name):
    with (FIXTURES / "seedbox-seeding.py").open() as checks:
        subprocess.run([*compose, "exec", "-T", "torrent-client", "python3", "-", name],
                       stdin=checks, env=env, check=True)


def retained_state(compose, env, password):
    client = [*compose, "exec", "-T", "-e", f"TR_AUTH={env['TRANSMISSION_USERNAME']}:{password}", "torrent-client"]
    for _ in range(60):
        info = subprocess.run([*client, "transmission-remote", "127.0.0.1:9091", "--authenv",
                               "--json", "--torrent", "all", "--info"], capture_output=True, env=env)
        if info.returncode == 0:
            rows = json.loads(info.stdout)["result"]["torrents"]
            for row in rows:
                if row["name"] == "retained-from-media" and row["status"] == 6 and row["percent_done"] == 1:
                    hashes = subprocess.check_output([*client, "sha256sum",
                        "/downloads/complete/retained-from-media/first",
                        "/downloads/complete/retained-from-media/second"], env=env)
                    return row["hash_string"], hashes
        time.sleep(1)
    raise AssertionError("The retained torrent did not resume seeding")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("previous_media", type=Path, help="Pre-cutover stacks/media directory from PR #78")
    previous = parser.parse_args().previous_media.resolve()
    project = "seedbox-access-" + uuid.uuid4().hex[:12]
    old_project = project + "-custom"
    secret = FIXTURES / "seedbox-access-password.txt"
    password = secret.read_text()
    env = {key: value for key, value in os.environ.items()
           if key in ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT")}
    env.update(TRANSMISSION_USERNAME=project, TRANSMISSION_USER_PASSWORD_FILE=str(secret),
               TRANSMISSION_TRAEFIK_HOST=LEGACY_HOST, SEEDBOX_TEST_ID=project)

    def run(*command):
        return subprocess.check_output(command, env=env, text=True).strip()

    def compose(directory, name, files):
        command = ["docker", "compose", "-p", name, "--env-file", str(directory / ".env.example")]
        for path in files:
            command.extend(["-f", str(directory / path)])
        return command

    stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
    stack = next(s["config"] for s in stacks if s["name"] == "seedbox")
    stack_directory = ROOT / stack["run_directory"]
    new = compose(stack_directory, project, stack["file_paths"])
    service = json.loads(run(*new, "config", "--format", "json"))["services"]["torrent-client"]
    env["SEEDBOX_BACKEND_ALIAS"] = service["container_name"]
    old = compose(previous, old_project, ["docker-compose.yml", "docker-compose.seedbox-v1.yml"])
    overlay = ["-f", str(FIXTURES / "seedbox-access.yml")]
    old += [*overlay, "-f", str(FIXTURES / "legacy-media.yml")]
    new += overlay

    def check_handover(expected_status):
        hook = shlex.split(stack["pre_deploy"]["command"])
        # Match by project/service alone, then by fixed name alone (custom -p).
        for legacy_project, legacy_name in (
            (old_project, project + "-unused"),
            (project + "-media", project + "-media-torrent-client"),
        ):
            command = [*hook, legacy_project, legacy_name]
            result = subprocess.run(command, cwd=stack_directory, env=env)
            assert result.returncode == expected_status, (command, result.returncode, expected_status)

    def owners():
        return run("docker", "ps", "--filter", f"volume={project}-profile",
                   "--format", '{{.Label "com.docker.compose.project"}}').splitlines()

    with ExitStack() as cleanup:
        for suffix in ("profile", "downloads", "watch"):
            volume = f"{project}-{suffix}"
            run("docker", "volume", "create", volume)
            cleanup.callback(run, "docker", "volume", "rm", volume)
        for command in (old, new):
            cleanup.callback(run, *command, "down", "--volumes", "--remove-orphans")
        run(*old, "up", "-d", "--wait", "--wait-timeout", "120",
            "streaming-server", "torrent-client", "reverse-proxy", "landing-page")
        run(*old, "exec", "-T", "torrent-client", "curl", "--silent", "--show-error", "--output", "/dev/null",
            "--retry-connrefused", "--retry", "60", "--retry-delay", "1", "http://127.0.0.1:9091/transmission/web/")
        assert owners() == [old_project]
        plex_address = run(*old, "port", "streaming-server", "32400")
        plex_id = run(*old, "ps", "-q", "streaming-server")
        address = run(*old, "port", "reverse-proxy", "80")
        # Restore each release on the same private listener allocated by Docker.
        env["SEEDBOX_TEST_HTTP_PORT"] = env["TRAEFIK_HTTP_PORT"] = address.split(":")[1]
        env["PLEX_PORT"] = plex_address.split(":")[1]

        def check_plex():
            assert run(*old, "ps", "--status", "running", "-q", "streaming-server") == plex_id
            connection = http.client.HTTPConnection(plex_address, timeout=5)
            try:
                connection.request("GET", "/identity")
                response = connection.getresponse()
                assert response.status == 200 and b"machineIdentifier" in response.read()
            finally:
                connection.close()

        seed(old, env, "retained-from-media")
        before = retained_state(old, env, password)
        check_owner_login(address, project, password, before[0], "/transmission/rpc", LEGACY_HOST)
        check_plex()

        def cut_over_to_seedbox():
            check_handover(1)
            run(*old, "stop", "torrent-client")
            assert owners() == []
            check_handover(1)
            run(*old, "rm", "-f", "torrent-client")
            check_handover(0)
            run(*old, "rm", "--stop", "-f", "landing-page", "reverse-proxy")
            check_plex()

            run(*new, "up", "-d", "--wait", "--wait-timeout", "60", "reverse-proxy", "landing-page")
            run(*new, "up", "-d", "--wait", "--no-deps", "torrent-client")
            assert owners() == [project]
            assert retained_state(new, env, password) == before
            # Probe the disposable proxy even if the test host uses port 9091.
            retired = subprocess.run([*new, "exec", "-T", "torrent-client", "curl", "--silent",
                                      "--noproxy", "*", "--max-time", "5", "http://reverse-proxy:9091/"],
                                     env=env, stdout=subprocess.DEVNULL)
            assert retired.returncode == 7, f"Expected a connection refusal on the old listener, got {retired.returncode}"

        cut_over_to_seedbox()
        check_access(address, project, password, plex_address, before[0])
        seed(new, env, "seed-in-place")
        check_plex()

        # Reverse the handover against the same three volumes and password.
        run(*new, "rm", "--stop", "-f", "torrent-client", "landing-page", "reverse-proxy")
        assert owners() == []
        run(*old, "up", "-d", "--wait", "reverse-proxy", "landing-page")
        run(*old, "up", "-d", "--no-deps", "torrent-client")
        assert owners() == [old_project]
        assert retained_state(old, env, password) == before
        check_owner_login(address, project, password, before[0], "/transmission/rpc", LEGACY_HOST)
        check_plex()
        # Repeat the explicit deployments using exactly the same files and environment.
        cut_over_to_seedbox()
        headers = check_owner_login(address, project, password, before[0])
        check_retired_routes(address, headers)
        check_plex()
        print("Handover, rollback and retry each kept a single profile owner, the seeding info hash, "
              "both file checksums and the running Plex instance.")


if __name__ == "__main__":
    main()
