"""Run inside the isolated Transmission image, with an HTTP seed on loopback."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time


NAME = sys.argv[1] if len(sys.argv) > 1 else "seed-in-place"
PIECES = {"first": b"a" * 16384, "second": b"b" * 16384}
INCOMPLETE = Path("/downloads/incomplete")
COMPLETE = Path("/downloads/complete")


class WebSeed(BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.removeprefix(f"/{NAME}/")
        if name not in PIECES:
            self.send_error(404)
            return
        if name == "second" and not self.server.release_second.wait(75):
            self.send_error(503)
            return
        data = PIECES[name]
        start, end = map(int, self.headers["Range"].removeprefix("bytes=").split("-"))
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        self.wfile.write(data[start:end + 1])


def remote(*args):
    response = subprocess.check_output([
        "transmission-remote", "127.0.0.1:9091", "--authenv", "--json", *args,
    ], timeout=10)
    return json.loads(response)["result"]


def wait_for(torrent_id, description, ready):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        torrent, = remote("--torrent", torrent_id, "--info")["torrents"]
        if ready(torrent):
            return torrent
        time.sleep(0.25)
    raise AssertionError(f"Timed out waiting for {description}. Last torrent details: {torrent}")


def main():
    password = Path(os.environ["FILE__PASS"]).read_text()
    os.environ["TR_AUTH"] = f"{os.environ['USER']}:{password}"
    session = remote("--session-info")
    assert session["incomplete_dir_enabled"] is True
    assert session["incomplete_dir"] == str(INCOMPLETE)
    assert session["download_dir"] == str(COMPLETE)
    assert session["seed_ratio_limited"] is False
    assert session["idle_seeding_limit_enabled"] is False
    assert session["peer_port_random_on_start"] is False
    assert session["port_forwarding_enabled"] is False

    with tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(("127.0.0.1", 0), WebSeed) as seed:
        source = Path(tmp, NAME)
        source.mkdir()
        for name, data in PIECES.items():
            (source / name).write_bytes(data)
        # One file per piece lets the daemon finish and flush the first file
        # while the HTTP seed withholds the second. No timing or bandwidth race.
        torrent_file = Path(tmp, "fixture.torrent")
        subprocess.run(["transmission-create", "--piecesize", "16", "--outfile", torrent_file,
                        "--webseed", f"http://127.0.0.1:{seed.server_port}/", source], check=True)
        seed.release_second = threading.Event()
        threading.Thread(target=seed.serve_forever, daemon=True).start()
        try:
            torrent_id = str(remote("--add", torrent_file)["torrent_added"]["id"])
            first = INCOMPLETE / NAME / "first"
            torrent = wait_for(torrent_id, "a partial download", lambda t:
                               t["status"] == 4 and 0 < t["percent_done"] < 1 and first.is_file())
            assert first.read_bytes() == PIECES["first"]
            original = first.stat()
            assert not (COMPLETE / NAME / "first").exists()
            # Both RPC mode enums define 0 as inheriting the global limit.
            assert torrent["seed_ratio_mode"] == 0
            assert torrent["seed_idle_mode"] == 0
            seed.release_second.set()
            wait_for(torrent_id, "seeding the completed files", lambda t:
                     t["status"] == 6 and t["percent_done"] == 1 and (COMPLETE / NAME / "first").is_file())
        finally:
            seed.release_second.set()
            seed.shutdown()

    for name, data in PIECES.items():
        assert (COMPLETE / NAME / name).read_bytes() == data
    assert os.path.samestat(original, (COMPLETE / NAME / "first").stat())
    assert not list((INCOMPLETE / NAME).glob("*"))
    torrent, = remote("--torrent", torrent_id, "--info")["torrents"]
    assert torrent["status"] == 6 and torrent["download_dir"] == str(COMPLETE)
    print("The new torrent inherited both disabled limits. Its original files moved to the completed directory and are seeding there.")


if __name__ == "__main__":
    main()
