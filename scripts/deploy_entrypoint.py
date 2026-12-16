"""Check the manual entrypoint deployment, optionally starting it on the Pi."""

import argparse
import json
import os
from pathlib import Path
import subprocess

from render_komodo_secrets import validate_entrypoint_lan_ip


STACK = Path(__file__).resolve().parents[1] / "stacks/entrypoint"
NETCUP = "10.77.77.2"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=STACK / ".env")
    parser.add_argument("--deploy", action="store_true", help="Run Compose up after validation")
    args = parser.parse_args()
    compose = ["docker", "compose", "--env-file", str(args.env_file), "-f", str(STACK / "docker-compose.yml")]

    # Let Compose apply its interpolation rules, including shell overrides.
    config = json.loads(subprocess.check_output([*compose, "config", "--format", "json"]))
    ports = config["services"]["reverse-proxy"]["ports"]
    bindings = [p.get("host_ip") for p in ports if str(p.get("published")) == "443"]
    if len(bindings) != 2 or NETCUP not in bindings:
        raise ValueError("Check ENTRYPOINT_LAN_IP. HTTPS requires one LAN and one Netcup binding.")
    bindings.remove(NETCUP)
    address, = bindings
    validate_entrypoint_lan_ip(address)
    if args.deploy:
        subprocess.run([*compose, "up", "-d"], check=True, env=dict(os.environ, ENTRYPOINT_LAN_IP=address))
    else:
        print("Private HTTPS bindings validated. No containers started.")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode)
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
