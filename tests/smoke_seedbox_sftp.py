#!/usr/bin/env python3
"""Exercise the Pi's SFTP account in a disposable, loopback-only SSH server."""

import configparser
import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "host/seedbox-sftp"
FIXTURE = ROOT / "tests/fixtures/seedbox-sftp"


def main():
    engine = os.environ.get("CONTAINER_ENGINE", "docker")
    unit = configparser.ConfigParser()
    unit.read(CONFIG / "srv-sftp-seedbox-complete.mount")
    mount = unit["Mount"]
    assert mount["Options"].split(",") == ["bind", "ro"]
    assert unit["Unit"]["RequiresMountsFor"] == mount["What"]
    source = Path(mount["What"])

    with tempfile.TemporaryDirectory(prefix="seedbox-sftp-") as tmp:
        folder = Path(tmp)
        media = folder / "seedbox"
        complete = media / "complete"
        complete.mkdir(parents=True)
        (complete / "content").touch()
        # Even permissive source modes must not allow SFTP writes.
        complete.chmod(0o777)
        (complete / "content").chmod(0o666)
        incomplete = media / "incomplete"
        incomplete.mkdir()
        (incomplete / "partial").write_text("partial\n")

        tag = f"seedbox-sftp-smoke:{folder.name}"
        subprocess.run([engine, "build", "-q", "-t", tag, "-f",
                        str(FIXTURE / "Dockerfile"), str(CONFIG)], check=True)
        try:
            # Give the server both views of the same inode, as on the Pi.
            with (FIXTURE / "check.sh").open() as checks:
                subprocess.run([
                    engine, "run", "--rm", "--network", "none", "-i",
                    "-v", f"{media}:{source.parent}:z",
                    "-v", f"{media / source.name}:{mount['Where']}:ro,z",
                    tag, "bash", "-se",
                ], stdin=checks, check=True)
        finally:
            subprocess.run([engine, "image", "rm", tag], check=True)


if __name__ == "__main__":
    main()
