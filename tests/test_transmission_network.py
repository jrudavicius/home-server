"""Deployment invariants; run host/portable/test_network.py for kernel checks."""

import configparser
import json
import os
from pathlib import Path
import subprocess
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]


def compose_config(stack):
    directory = ROOT / "stacks" / stack
    # Do not let an operator's shell override the committed example settings.
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("TRANSMISSION_", "PLEX_", "MEDIA_", "STORAGE_", "SEEDBOX_", "TRANSCODE_"))}
    # The credential template is deliberately empty; use a test-only username.
    env["TRANSMISSION_USERNAME"] = "test-only-user"
    result = subprocess.run(
        ["docker", "compose", "--env-file", str(directory / ".env.example"),
         "-f", str(directory / "docker-compose.yml"), "config", "--format", "json"],
        check=True, capture_output=True, text=True, env=env,
    )
    return json.loads(result.stdout)


class TransmissionNetworking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = compose_config("media")
        cls.entrypoint = compose_config("entrypoint")
        cls.tx = cls.media["services"]["torrent-client"]
        cls.proxy = cls.entrypoint["services"]["reverse-proxy"]

    def test_no_vpn_container_or_shared_namespace(self):
        self.assertEqual(set(self.media["services"]), {"streaming-server", "torrent-client"})
        self.assertNotIn("network_mode", self.tx)
        self.assertFalse(self.tx.get("depends_on"))
        self.assertNotIn("wireguard_config", self.media.get("secrets", {}))

    def test_seedbox_downloads_and_completed_export_use_the_seedbox_directory(self):
        variables = tomllib.loads((ROOT / "komodo/variables.toml").read_text())["variable"]
        paths = {v["name"]: v["value"] for v in variables}
        storage = Path(paths["STORAGE_PATH"])
        self.assertEqual(storage, Path("/srv/storage"))
        seedbox = storage / "seedbox"

        stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
        media_stack = next(s["config"] for s in stacks if s["name"] == "media")
        stack_env = media_stack["environment"].splitlines()
        self.assertIn("STORAGE_PATH=[[STORAGE_PATH]]", stack_env)
        self.assertIn("SEEDBOX_PATH=[[STORAGE_PATH]]/seedbox", stack_env)

        mounts = {m["target"]: Path(m["source"]) for m in self.tx["volumes"] if m["type"] == "bind"}
        self.assertEqual(mounts["/downloads"], seedbox)
        self.assertEqual(mounts["/watch"], seedbox / "watch")
        self.assertNotIn(Path(paths["MEDIA_PATH"]), mounts.values())

        plex = self.media["services"]["streaming-server"]
        library = next(m["source"] for m in plex["volumes"] if m["target"] == "/data")
        self.assertEqual(library, paths["MEDIA_PATH"])

        export = configparser.ConfigParser()
        export.read(ROOT / "host/seedbox-sftp/srv-sftp-seedbox-complete.mount")
        self.assertEqual(Path(export["Unit"]["ConditionPathIsMountPoint"]), storage)
        self.assertEqual(Path(export["Mount"]["What"]), seedbox / "complete")

    def test_transmission_has_only_protected_egress_and_internal_ui(self):
        self.assertEqual(set(self.tx["networks"]), {"transmission_vpn", "transmission_ui"})
        egress = self.tx["networks"]["transmission_vpn"]
        self.assertNotIn("ipv4_address", egress)
        self.assertNotIn("mac_address", egress)
        self.assertGreater(egress["gw_priority"], self.tx["networks"]["transmission_ui"].get("gw_priority", 0))
        self.assertFalse(self.tx.get("ports"))

    def test_networks_must_exist_before_transmission_starts(self):
        for name in ("transmission_vpn", "transmission_ui"):
            network = self.media["networks"][name]
            self.assertTrue(network["external"])
            self.assertEqual(network["name"], name)

    def test_ui_network_cannot_supply_internet_gateway(self):
        ui = self.entrypoint["networks"]["transmission_ui"]
        self.assertEqual(ui["name"], self.media["networks"]["transmission_ui"]["name"])
        self.assertTrue(ui["internal"])
        self.assertFalse(ui["enable_ipv6"])
        self.assertEqual(set(self.proxy["networks"]), {"default", "transmission_ui"})

    def test_dns_and_ipv6_cannot_use_host_defaults(self):
        self.assertEqual(self.tx["dns"], ["10.2.0.1"])
        for scope in ("all", "default"):
            self.assertEqual(self.tx["sysctls"][f"net.ipv6.conf.{scope}.disable_ipv6"], "1")

    def test_web_port_owned_only_by_traefik(self):
        owners = []
        for config in (self.media, self.entrypoint):
            for service, settings in config["services"].items():
                for port in settings.get("ports", []):
                    if str(port.get("published")) == "9091":
                        owners.append(service)
        self.assertEqual(owners, ["reverse-proxy"])
        self.assertIn("--entrypoints.torrent-client.address=:9091", self.proxy["command"])
        routes = (ROOT / "stacks/entrypoint/traefik/dynamic.yml").read_text()
        self.assertIn('url: "http://media-torrent-client:9091"', routes)
        self.assertIn("torrent-client-direct:", routes)
        self.assertNotIn("media-vpn", routes)

    def test_plex_remains_on_ordinary_network(self):
        plex = self.media["services"]["streaming-server"]
        self.assertEqual(set(plex["networks"]), {"default"})
        self.assertEqual(self.media["networks"]["default"]["name"], "portainer_network")

    def test_missing_proton_dns_fails_configuration(self):
        directory = ROOT / "stacks/media"
        env = os.environ.copy()
        env["TRANSMISSION_USERNAME"] = "test-only-user"
        env["TRANSMISSION_DNS"] = ""
        result = subprocess.run(
            ["docker", "compose", "--env-file", str(directory / ".env.example"),
             "-f", str(directory / "docker-compose.yml"), "config", "--quiet"],
            capture_output=True, text=True, env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TRANSMISSION_DNS", result.stderr)


if __name__ == "__main__":
    unittest.main()
