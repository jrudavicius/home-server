"""Render Core secrets from the bootstrap container's environment, never logging values."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import sys
import tempfile


REQUIRED = (
    "GRAFANA_ADMIN_USER",
    "GRAFANA_ADMIN_PASSWORD",
    "TORRENT_CLIENT_USERNAME",
)
OPTIONAL = (
    "ENTRYPOINT_LAN_IP",
    "ENTRYPOINT_ACME_EMAIL",
    "NGROK_AUTHTOKEN",
    "PLEX_CLAIM",
    "GRAFANA_DISCORD_WEBHOOK_URL",
)
# Native Alerter URLs are interpolated directly, not written to a Stack .env.
RAW_OPTIONAL = ("KOMODO_DISCORD_WEBHOOK_URL",)


def validate_entrypoint_lan_ip(address):
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        raise ValueError("ENTRYPOINT_LAN_IP must be a private LAN IPv4 address") from None
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    tunnels = ("10.77.77.0/24", "10.2.0.0/24")
    if not any(ip in ipaddress.ip_network(net) for net in private) or any(
            ip in ipaddress.ip_network(net) for net in tunnels):
        raise ValueError("ENTRYPOINT_LAN_IP must be a LAN address outside the tunnels")


def core_config(environment):
    missing = [name for name in REQUIRED if not environment.get(name, "").strip()]
    if missing:
        raise ValueError("Set nonempty bootstrap values for: " + ", ".join(missing))

    # Keep the location-specific address out of Git. Core can still start
    # without it for recovery, but the entrypoint stack requires it.
    address = environment.get("ENTRYPOINT_LAN_IP")
    if address:
        validate_entrypoint_lan_ip(address)

    secrets = {}
    for name in REQUIRED + OPTIONAL + RAW_OPTIONAL:
        value = environment.get(name, "")
        if any(ord(character) < 32 for character in value):
            raise ValueError(name + " must be a single-line value without control characters")
        if name in RAW_OPTIONAL:
            secrets[name] = value
            continue
        # Komodo preserves this quoting when writing its Stack .env file.
        # Double quotes escape quotes/backslashes; $$ prevents Compose from
        # treating a literal dollar in a credential as variable interpolation.
        encoded = json.dumps(value, ensure_ascii=False).replace("$", "$$")
        # Komodo's key/value parser strips everything after a literal " #",
        # even inside quotes. This expansion is always empty, whether or not
        # the named variable exists, and prevents that sequence until Compose
        # reads the generated .env. Add it after escaping the input's dollars.
        secrets[name] = encoded.replace(" #", " ${KOMODO_BOOTSTRAP_EMPTY:+}#")
    return {"secrets": secrets}


def write_config(config, destination):
    destination = Path(destination)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination.parent.chmod(0o700)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            os.fchmod(output.fileno(), 0o600)
            json.dump(config, output, ensure_ascii=False, indent=2)
            output.write("\n")
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="/bootstrap/core.config.json")
    args = parser.parse_args()
    try:
        config = core_config(os.environ)
        write_config(config, args.output)
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except OSError:
        print("Unable to write the Komodo bootstrap config; check volume permissions.", file=sys.stderr)
        return 1
    print("Komodo application secrets prepared.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
