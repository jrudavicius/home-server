#!/usr/bin/env python3
"""Exercise the owner's stock Transmission web interface through the production proxy."""

import base64
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

from playwright.sync_api import expect, sync_playwright
from torf import Torrent


ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "stacks/media"


def read_list(address, headers):
    fields = ["hash_string", "name", "total_size", "status", "upload_ratio"]
    request = {"jsonrpc": "2.0", "id": 1, "method": "torrent_get", "params": {"fields": fields}}
    connection = http.client.HTTPConnection(address, timeout=5)
    try:
        connection.request("POST", "/transmission/rpc", json.dumps(request),
                           {"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        return response.status, response.getheader("X-Transmission-Session-Id"), response.read()
    finally:
        connection.close()


def authenticated_list(address, headers):
    status, session, body = read_list(address, headers)
    if status == 409 and session:
        headers["X-Transmission-Session-Id"] = session
        status, _, body = read_list(address, headers)
    if status != 200:
        raise AssertionError(f"Authenticated torrent-list request returned {status}, expected 200")
    reply = json.loads(body)
    if reply.get("id") != 1 or not isinstance(reply.get("result", {}).get("torrents"), list):
        raise AssertionError(f"Expected a torrent list, received {reply!r}")
    return reply["result"]["torrents"]


def check_upload(address, username, password, headers):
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

            def session_reply(response):
                return (response.url.endswith("/transmission/rpc") and response.status == 200
                        and response.request.post_data_json.get("method") == "session_get")

            with page.expect_response(session_reply) as session:
                page.goto(f"http://{address}/transmission/web/")
            version = session.value.json()["result"]["version"]
            if version.split()[0] != "4.1.4":
                raise AssertionError(f"Expected the pinned Transmission 4.1.4, received {version}")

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

        torrents = authenticated_list(address, headers)
        expected = {"hash_string": torrent.infohash, "name": content.name, "total_size": torrent.size,
                    "status": 4, "upload_ratio": 0}  # Transmission status 4 is downloading.
        if not any(expected.items() <= row.items() for row in torrents):
            raise AssertionError(f"Missing uploaded torrent {expected!r} in authenticated list {torrents!r}")
        print(f"Stock Transmission {version} uploaded {content.name} ({torrent.infohash}). "
              "Inspector size, ratio, downloading state, tracker and announce result verified.")


def check_access(address, username, password):
    for _ in range(60):
        try:
            status, _, _ = read_list(address, {})
        except OSError:
            pass  # The proxy may still be starting.
        else:
            if status == 401:
                break
            if status not in (404, 502, 503, 504):
                raise AssertionError(f"Anonymous torrent-list request returned {status}, expected 401")
        time.sleep(1)
    else:
        raise AssertionError("Transmission did not return its authentication challenge through Traefik")

    credentials = base64.b64encode(f"{username}:{password}".encode()).decode("ascii")
    headers = {"Authorization": f"Basic {credentials}"}
    authenticated_list(address, headers)
    print("Traefik returned 401 to the anonymous client and the torrent list to the signed-in owner.")
    check_upload(address, username, password, headers)


def main():
    project = "seedbox-access-" + uuid.uuid4().hex[:12]
    # A unique login and public fixture text exercise the same file-backed Compose secret as the Pi.
    secret = ROOT / "tests/fixtures/seedbox-access-password.txt"
    env = {key: value for key, value in os.environ.items()
           if key in ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT")}
    env.update(TRANSMISSION_USERNAME=project, TRANSMISSION_USER_PASSWORD_FILE=str(secret),
               MEDIA_PATH="/example/seedbox-media")
    compose = ["docker", "compose", "-p", project, "--env-file", str(MEDIA / ".env.example"),
               "-f", str(MEDIA / "docker-compose.yml"),
               "-f", str(MEDIA / "docker-compose.seedbox-v1.yml")]

    # Give Traefik the same backend name on the fixture's project-scoped UI bridge.
    media = json.loads(subprocess.check_output([*compose, "config", "--format", "json"], env=env))
    service = media["services"]["torrent-client"]
    media_root = Path(env["MEDIA_PATH"])
    for service_name, target, source in (
        ("streaming-server", "/data", media_root),
        ("torrent-client", "/media", media_root),
        ("torrent-client", "/downloads", media_root / "seedbox"),
        ("torrent-client", "/watch", media_root / "watch"),
    ):
        mounts = media["services"][service_name]["volumes"]
        mount = next(item for item in mounts if item["target"] == target)
        if (mount["type"] != "bind" or mount["source"] != str(source)
                or mount.get("read_only") or mount.get("bind", {}).get("create_host_path")):
            raise AssertionError(f"{service_name}:{target} must use existing writable disk storage: {mount}")
    env["SEEDBOX_BACKEND_ALIAS"] = service["container_name"]
    compose.extend(["-f", str(ROOT / "tests/fixtures/seedbox-access.yml")])
    try:
        subprocess.run([*compose, "up", "-d", "--wait", "--wait-timeout", "60",
                        "torrent-client", "reverse-proxy"], env=env, check=True)
        address = subprocess.check_output([*compose, "port", "reverse-proxy", "9091"],
                                          env=env, text=True).strip()
        check_access(address, env["TRANSMISSION_USERNAME"], secret.read_text())
        with (ROOT / "tests/fixtures/seedbox-seeding.py").open() as checks:
            subprocess.run([*compose, "exec", "-T", "torrent-client", "python3", "-"],
                           stdin=checks, env=env, check=True)
    finally:
        subprocess.run([*compose, "down", "--volumes", "--remove-orphans"], env=env, check=True)


if __name__ == "__main__":
    main()
