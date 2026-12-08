#!/usr/bin/env python3
"""Read the Seedbox torrent list through the production proxy with disposable credentials."""

import base64
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import uuid


ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "stacks/media"


def read_list(address, headers):
    request = {"jsonrpc": "2.0", "id": 1, "method": "torrent_get", "params": {"fields": ["id"]}}
    connection = http.client.HTTPConnection(address, timeout=5)
    try:
        connection.request("POST", "/transmission/rpc", json.dumps(request),
                           {"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        return response.status, response.getheader("X-Transmission-Session-Id"), response.read()
    finally:
        connection.close()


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
    status, session, body = read_list(address, headers)
    if status == 409 and session:
        headers["X-Transmission-Session-Id"] = session
        status, _, body = read_list(address, headers)
    if status != 200:
        raise AssertionError(f"Authenticated torrent-list request returned {status}, expected 200")
    reply = json.loads(body)
    if reply.get("id") != 1 or not isinstance(reply.get("result", {}).get("torrents"), list):
        raise AssertionError(f"Expected a torrent list, received {reply!r}")
    print("Traefik returned 401 to the anonymous client and the torrent list to the signed-in owner.")


def main():
    project = "seedbox-access-" + uuid.uuid4().hex[:12]
    with tempfile.TemporaryDirectory(prefix=project + "-") as temporary:
        password = secrets.token_urlsafe(24)
        secret = Path(temporary) / "password"
        secret.write_text(password)

        env = {key: value for key, value in os.environ.items()
               if key in ("PATH", "HOME", "TMPDIR", "DOCKER_HOST", "DOCKER_CONTEXT")}
        env.update(TRANSMISSION_USERNAME="test-owner", TRANSMISSION_USER_PASSWORD_FILE=str(secret))
        compose = ["docker", "compose", "-p", project, "--env-file", str(MEDIA / ".env.example"),
                   "-f", str(MEDIA / "docker-compose.yml"),
                   "-f", str(MEDIA / "docker-compose.seedbox-v1.yml")]

        # Give Traefik the same backend name on the fixture's project-scoped UI bridge.
        media = json.loads(subprocess.check_output([*compose, "config", "--format", "json"], env=env))
        env["SEEDBOX_BACKEND_ALIAS"] = media["services"]["torrent-client"]["container_name"]
        compose.extend(["-f", str(ROOT / "tests/fixtures/seedbox-access.yml")])
        try:
            subprocess.run([*compose, "up", "-d", "--wait", "--wait-timeout", "60",
                            "torrent-client", "reverse-proxy"], env=env, check=True)
            address = subprocess.check_output([*compose, "port", "reverse-proxy", "9091"],
                                              env=env, text=True).strip()
            check_access(address, env["TRANSMISSION_USERNAME"], password)
        finally:
            subprocess.run([*compose, "down", "--volumes", "--remove-orphans"], env=env, check=True)


if __name__ == "__main__":
    main()
