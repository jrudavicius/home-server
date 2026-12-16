"""Deployment invariants; run host/portable/test_network.py for kernel checks."""

import json
import os
from pathlib import Path
import subprocess
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[3]


def compose_config(directory, overlay=None, **overrides):
    directory = ROOT / directory
    # Do not let an operator's shell override the committed example settings.
    env = {key: value for key, value in os.environ.items() if key in ("PATH", "HOME", "TMPDIR")}
    # The credential template is deliberately empty; use a test-only username.
    env["TORRENT_CLIENT_USERNAME"] = "test-only-user"
    env["ENTRYPOINT_ACME_EMAIL"] = "acme-fixture@example.invalid"
    env.update(overrides)
    command = ["docker", "compose", "--env-file", str(directory / ".env.example"),
               "-f", str(directory / "docker-compose.yml")]
    if overlay:
        command.extend(["-f", str(directory / overlay)])
    result = subprocess.run(
        [*command, "config", "--format", "json"],
        check=True, capture_output=True, text=True, env=env,
    )
    return json.loads(result.stdout)


class SeedboxNetworking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.media = compose_config("stacks/media")
        cls.seedbox = compose_config("services/seedbox")
        cls.entrypoint = compose_config("stacks/entrypoint")
        cls.client = cls.seedbox["services"]["torrent-client"]
        cls.proxy = cls.entrypoint["services"]["reverse-proxy"]

    def test_no_vpn_container_or_shared_namespace(self):
        self.assertEqual(self.seedbox["name"], "seedbox")
        self.assertEqual(set(self.seedbox["services"]), {"torrent-client", "mousehole", "mam-recovery"})
        self.assertEqual(set(self.media["services"]), {"streaming-server"})
        self.assertNotIn("network_mode", self.client)
        self.assertFalse(self.client.get("depends_on"))
        self.assertNotIn("wireguard_config", self.seedbox.get("secrets", {}))

    def test_mousehole_shares_protected_routes_and_only_the_worker_reads_state(self):
        updater = self.seedbox["services"]["mousehole"]
        worker = self.seedbox["services"]["mam-recovery"]
        for key in ("networks", "dns", "sysctls"):
            self.assertEqual(updater[key], self.client[key])
        self.assertNotIn("network_mode", updater)
        self.assertFalse(updater.get("ports"))
        self.assertFalse(worker.get("ports"))
        self.assertEqual(set(worker["networks"]), {"seedbox_ui"})
        self.assertEqual(updater["environment"]["MOUSEHOLE_UPDATE_INTERVAL_SECONDS"], "300")
        self.assertEqual(updater["environment"]["MOUSEHOLE_MAM_REQUEST_TIMEOUT_SECONDS"], "10")
        self.assertEqual(updater["restart"], "unless-stopped")
        self.assertEqual(worker["cap_drop"], ["ALL"])
        self.assertEqual({s["source"] for s in worker["secrets"]}, {
            "mousehole_token", "torrent_client_user_password", "mam_tracker_policy"})
        self.assertNotIn("torrent_client_username", self.seedbox["secrets"])
        self.assertEqual(self.client["environment"]["USER"], "test-only-user")
        rpc = next(v for v in worker["volumes"] if v["target"] == "/run/seedbox-rpc")
        self.assertTrue(rpc["read_only"])
        self.assertEqual(rpc["source"], "seedbox_rpc")
        self.assertFalse(any("docker.sock" in v["target"] for v in worker["volumes"]))
        self.assertEqual(updater["image"].split("@")[0], "tmmrtn/mousehole:0.6.0")

    def test_komodo_propagates_default_and_custom_mam_paths(self):
        variables = tomllib.loads((ROOT / "komodo/variables.toml").read_text())["variable"]
        stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
        env = next(s["config"]["environment"] for s in stacks if s["name"] == "seedbox")
        for key in ("MAM_STATE_PATH", "MAM_SECRET_PATH"):
            var = next(v for v in variables if v["name"] == key)
            self.assertFalse(var["is_secret"])
            self.assertIn(f"{key}=[[{key}]]", env.splitlines())
        defaults = {v["name"]: v["value"] for v in variables}
        custom = compose_config("services/seedbox", MAM_STATE_PATH="/alt/state", MAM_SECRET_PATH="/alt/files")
        for config, state, files in ((self.seedbox, defaults["MAM_STATE_PATH"], defaults["MAM_SECRET_PATH"]),
                                     (custom, "/alt/state", "/alt/files")):
            for service, directory in (("mousehole", "mousehole"), ("mam-recovery", "recovery")):
                mounts = config["services"][service]["volumes"]
                self.assertIn(f"{state}/{directory}", [m["source"] for m in mounts])
            for name in ("mousehole_seed", "mousehole_token", "mousehole_password", "mam_tracker_policy"):
                self.assertEqual(Path(config["secrets"][name]["file"]).parent, Path(files))

    def test_seedbox_has_its_own_deployment_after_entrypoint_and_media(self):
        procedures = tomllib.loads((ROOT / "komodo/procedures.toml").read_text())["procedure"]
        deploy = next(p for p in procedures if p["name"] == "home-server-deploy")
        stages = deploy["config"]["stage"]
        positions = {}
        for index, stage in enumerate(stages):
            for entry in stage["executions"]:
                action = entry["execution"]
                if action["type"] == "DeployStackIfChanged":
                    positions[action["params"]["stack"]] = index
        seedbox = stages[positions["seedbox"]]
        self.assertEqual(seedbox["name"], "seedbox")
        self.assertEqual(len(seedbox["executions"]), 1)
        self.assertLess(positions["entrypoint"], positions["seedbox"])
        self.assertLess(positions["media"], positions["seedbox"])

    def test_seedbox_downloads_use_the_seedbox_directory(self):
        variables = tomllib.loads((ROOT / "komodo/variables.toml").read_text())["variable"]
        paths = {v["name"]: v["value"] for v in variables}
        storage = Path(paths["STORAGE_PATH"])
        self.assertEqual(storage, Path("/srv/storage"))
        seedbox = storage / "seedbox"

        stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
        stack = next(s["config"] for s in stacks if s["name"] == "seedbox")
        self.assertEqual(stack["project_name"], "seedbox")
        stack_env = stack["environment"].splitlines()
        self.assertIn("STORAGE_PATH=[[STORAGE_PATH]]", stack_env)
        self.assertIn("SEEDBOX_PATH=[[STORAGE_PATH]]/seedbox", stack_env)

        mounts = {m["target"]: m for m in self.client["volumes"] if m["type"] == "bind"}
        for target, source in (("/downloads", seedbox), ("/watch", seedbox / "watch")):
            mount = mounts[target]
            self.assertEqual(Path(mount["source"]), source)
            self.assertFalse(mount.get("read_only"))
            self.assertFalse(mount["bind"].get("create_host_path"))
        self.assertEqual(mounts["/config"]["source"], paths["TORRENT_CLIENT_CONFIG_PATH"])
        self.assertFalse(mounts["/config"]["bind"].get("create_host_path"))
        self.assertEqual(self.seedbox["secrets"]["torrent_client_user_password"]["file"],
                         paths["TORRENT_CLIENT_USER_PASSWORD_FILE"])
        profile = Path(paths["TORRENT_CLIENT_CONFIG_PATH"])
        password = Path(paths["TORRENT_CLIENT_USER_PASSWORD_FILE"])
        self.assertEqual(profile, Path("/srv/server/config/torrent-client"))
        self.assertEqual(password, Path("/srv/server/secrets/torrent-client/torrent_client_user_password.txt"))
        self.assertFalse(password.is_relative_to(profile))
        self.assertFalse(password.is_relative_to(ROOT))
        self.assertEqual(self.client["environment"]["FILE__PASS"], "/run/secrets/torrent_client_user_password")
        secret, = self.client["secrets"]
        self.assertEqual(secret["source"], "torrent_client_user_password")
        self.assertEqual(Path("/run/secrets") / secret["target"],
                         Path(self.client["environment"]["FILE__PASS"]))
        self.assertNotIn(paths["MEDIA_PATH"], [m["source"] for m in mounts.values()])

        plex = self.media["services"]["streaming-server"]
        library = next(m["source"] for m in plex["volumes"] if m["target"] == "/data")
        self.assertEqual(library, paths["MEDIA_PATH"])

    def test_torrent_client_has_only_protected_egress_and_internal_ui(self):
        self.assertEqual(set(self.client["networks"]), {"seedbox_vpn", "seedbox_ui"})
        egress = self.client["networks"]["seedbox_vpn"]
        self.assertNotIn("ipv4_address", egress)
        self.assertNotIn("mac_address", egress)
        self.assertGreater(egress["gw_priority"], self.client["networks"]["seedbox_ui"].get("gw_priority", 0))
        self.assertFalse(self.client.get("ports"))
        self.assertNotIn("PEERPORT", self.client["environment"])

    def test_networks_must_exist_before_torrent_client_starts(self):
        for name in ("seedbox_vpn", "seedbox_ui"):
            network = self.seedbox["networks"][name]
            self.assertTrue(network["external"])
            self.assertEqual(network["name"], name)

    def test_ui_network_cannot_supply_internet_gateway(self):
        ui = self.entrypoint["networks"]["seedbox_ui"]
        self.assertEqual(ui["name"], self.seedbox["networks"]["seedbox_ui"]["name"])
        self.assertTrue(ui["internal"])
        self.assertFalse(ui["enable_ipv6"])
        self.assertEqual(set(self.proxy["networks"]), {"default", "seedbox_ui"})

    def test_dns_and_ipv6_cannot_use_host_defaults(self):
        self.assertEqual(self.client["dns"], ["10.2.0.1"])
        for scope in ("all", "default"):
            self.assertEqual(self.client["sysctls"][f"net.ipv6.conf.{scope}.disable_ipv6"], "1")

    def test_private_https_has_no_wildcard_binding_or_raw_client_port(self):
        proxy = compose_config("stacks/entrypoint", ENTRYPOINT_LAN_IP="192.168.9.8")["services"]["reverse-proxy"]
        self.assertEqual({(p.get("host_ip"), p["target"], p["published"]) for p in proxy["ports"]},
                         {(None, 80, "80"), ("192.168.9.8", 443, "443"), ("10.77.77.2", 443, "443")})
        for config in (self.media, self.entrypoint, self.seedbox):
            for settings in config["services"].values():
                for port in settings.get("ports", []):
                    self.assertNotEqual(str(port.get("published")), "9091")

    def test_only_proxy_can_request_certificates(self):
        proxy = self.proxy
        self.assertEqual(proxy["dns"], ["10.2.0.1"])
        self.assertNotIn("DUCKDNS_TOKEN", proxy["environment"])
        token = proxy["environment"]["DUCKDNS_TOKEN_FILE"]
        mounts = {m["target"]: m for m in proxy["volumes"]}
        self.assertTrue(mounts[token]["read_only"])
        # Compose versions differ on whether false fields are omitted from JSON.
        for target in (token, "/acme"):
            self.assertEqual(mounts[target]["type"], "bind")
            self.assertFalse(mounts[target].get("bind", {}).get("create_host_path"))
        self.assertEqual(proxy["logging"]["driver"], "none")
        flags = proxy["command"]
        self.assertIn("--log.level=FATAL", flags)
        self.assertIn("--certificatesresolvers.private.acme.dnschallenge.provider=duckdns", flags)
        self.assertIn("--entrypoints.private.http.tls.domains[0].main=homewherever.duckdns.org", flags)
        self.assertIn("--entrypoints.private.http.tls.domains[0].sans=*.homewherever.duckdns.org", flags)
        for service in [self.entrypoint["services"]["landing-page"], *self.seedbox["services"].values()]:
            self.assertNotIn("DUCKDNS", json.dumps(service))
            self.assertFalse({m["source"] for m in service.get("volumes", [])} &
                             {mounts[token]["source"], mounts["/acme"]["source"]})

    def test_acme_resolvers_require_a_private_email_and_use_separate_accounts(self):
        stacks = tomllib.loads((ROOT / "komodo/stacks.toml").read_text())["stack"]
        env = next(s["config"]["environment"] for s in stacks if s["name"] == "entrypoint")
        self.assertIn("ENTRYPOINT_ACME_EMAIL=[[ENTRYPOINT_ACME_EMAIL]]", env.splitlines())
        for resolver, overlay, store in (
            ("private", None, "acme.json"),
            ("staging", "docker-compose.staging.yml", "staging.json"),
        ):
            with self.subTest(resolver=resolver):
                with self.assertRaises(subprocess.CalledProcessError) as error:
                    compose_config("stacks/entrypoint", overlay, ENTRYPOINT_ACME_EMAIL="")
                self.assertIn("ENTRYPOINT_ACME_EMAIL", error.exception.stderr)
                proxy = compose_config("stacks/entrypoint", overlay)["services"]["reverse-proxy"]
                flags = proxy["command"]
                prefix = f"--certificatesresolvers.{resolver}.acme."
                self.assertIn(prefix + "email=acme-fixture@example.invalid", flags)
                self.assertIn(prefix + "storage=/acme/" + store, flags)
                self.assertIn(f"--entrypoints.private.http.tls.certresolver={resolver}", flags)
                if resolver == "staging":
                    self.assertIn(prefix + "caserver=https://acme-staging-v02.api.letsencrypt.org/directory", flags)
                    self.assertEqual([(p["host_ip"], p["published"], p["target"]) for p in proxy["ports"]],
                                     [("127.0.0.1", "18443", 443)])
                else:
                    self.assertFalse(any("caserver=" in arg for arg in flags))

    def test_mousehole_only_accepts_its_private_https_origin(self):
        env = self.seedbox["services"]["mousehole"]["environment"]
        self.assertEqual(env["MOUSEHOLE_ALLOWED_ORIGINS"], "https://mousehole.homewherever.duckdns.org")
        self.assertEqual(set(env["MOUSEHOLE_ALLOWED_HOSTS"].split(",")),
                         {"mousehole.homewherever.duckdns.org", "localhost:5010", "mousehole:5010"})

    def test_plex_remains_on_ordinary_network(self):
        plex = self.media["services"]["streaming-server"]
        self.assertEqual(set(plex["networks"]), {"default"})
        self.assertEqual(self.media["networks"]["default"]["name"], "portainer_network")

    def test_missing_proton_dns_fails_configuration(self):
        directory = ROOT / "services/seedbox"
        env = os.environ.copy()
        env["TORRENT_CLIENT_USERNAME"] = "test-only-user"
        env["TORRENT_CLIENT_DNS"] = ""
        result = subprocess.run(
            ["docker", "compose", "--env-file", str(directory / ".env.example"),
             "-f", str(directory / "docker-compose.yml"), "config", "--quiet"],
            capture_output=True, text=True, env=env,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("TORRENT_CLIENT_DNS", result.stderr)


if __name__ == "__main__":
    unittest.main()
