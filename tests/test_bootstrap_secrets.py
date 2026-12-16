import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/render_komodo_secrets.py"
spec = importlib.util.spec_from_file_location("bootstrap", SCRIPT)
bootstrap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bootstrap)


class BootstrapSecretsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.output = self.folder / "private/core.config.json"
        self.values = {name: "test-only-" + name.lower() for name in bootstrap.REQUIRED}

    def run_bootstrap(self, values):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, values, clear=True), patch.object(
            sys, "argv", [str(SCRIPT), "--output", str(self.output)]
        ), contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = bootstrap.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_rerun_replaces_values_privately_without_logging_them(self):
        for value in ("first-test-password", "replacement-test-password"):
            self.values["GRAFANA_ADMIN_PASSWORD"] = value
            code, stdout, stderr = self.run_bootstrap(self.values)
            self.assertEqual(code, 0, stderr)
            self.assertNotIn(value, stdout + stderr)
            config = json.loads(self.output.read_text())
            self.assertEqual(json.loads(config["secrets"]["GRAFANA_ADMIN_PASSWORD"]), value)
            self.assertEqual(stat.S_IMODE(self.output.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.output.parent.stat().st_mode), 0o700)
            self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_missing_or_blank_values_preserve_previous_config(self):
        self.assertEqual(self.run_bootstrap(self.values)[0], 0)
        previous = self.output.read_bytes()
        for name in bootstrap.REQUIRED:
            for invalid in (None, "", "   "):
                with self.subTest(name=name, invalid=invalid):
                    values = self.values.copy()
                    if invalid is None:
                        values.pop(name)
                    else:
                        values[name] = invalid
                    code, stdout, stderr = self.run_bootstrap(values)
                    self.assertEqual(code, 1)
                    self.assertIn(name, stderr)
                    for value in self.values.values():
                        self.assertNotIn(value, stdout + stderr)
                    self.assertEqual(self.output.read_bytes(), previous)

    def test_rejects_multiline_credentials_without_creating_output(self):
        for name in bootstrap.REQUIRED + bootstrap.OPTIONAL + bootstrap.RAW_OPTIONAL:
            with self.subTest(name=name):
                values = dict(self.values, **{name: "private-value\nINJECTED=yes"})
                code, stdout, stderr = self.run_bootstrap(values)
                self.assertEqual(code, 1)
                self.assertIn(name, stderr)
                self.assertNotIn("private-value", stdout + stderr)
                self.assertFalse(self.output.exists())

    def test_only_declared_secrets_are_exported_and_optional_values_can_be_empty(self):
        values = dict(self.values, KOMODO_DATABASE_PASSWORD="do-not-export")
        config = bootstrap.core_config(values)
        self.assertEqual(set(config), {"secrets"})
        self.assertEqual(set(config["secrets"]),
                         set(bootstrap.REQUIRED + bootstrap.OPTIONAL + bootstrap.RAW_OPTIONAL))
        self.assertEqual(config["secrets"]["PLEX_CLAIM"], '""')
        self.assertEqual(config["secrets"]["NGROK_AUTHTOKEN"], '""')
        self.assertEqual(config["secrets"]["GRAFANA_DISCORD_WEBHOOK_URL"], '""')
        self.assertEqual(config["secrets"]["KOMODO_DISCORD_WEBHOOK_URL"], '')
        self.assertNotIn("do-not-export", json.dumps(config))

    def test_torrent_client_username_is_a_required_core_secret(self):
        config = bootstrap.core_config(self.values)
        self.assertEqual(json.loads(config["secrets"]["TORRENT_CLIENT_USERNAME"]),
                         self.values["TORRENT_CLIENT_USERNAME"])
        values = {key: value for key, value in self.values.items() if key != "TORRENT_CLIENT_USERNAME"}
        with self.assertRaisesRegex(ValueError, "TORRENT_CLIENT_USERNAME"):
            bootstrap.core_config(values)

    def test_entrypoint_binding_rejects_non_lan_addresses(self):
        for addr in ("0.0.0.0", "127.0.0.1", "2001:db8::1", "203.0.113.1", "10.77.77.2", "10.2.0.1", "invalid"):
            with self.subTest(addr=addr), self.assertRaisesRegex(ValueError, "ENTRYPOINT_LAN_IP"):
                bootstrap.core_config(dict(self.values, ENTRYPOINT_LAN_IP=addr))
        config = bootstrap.core_config(dict(self.values, ENTRYPOINT_LAN_IP="192.168.9.8"))
        self.assertEqual(json.loads(config["secrets"]["ENTRYPOINT_LAN_IP"]), "192.168.9.8")

    def test_entrypoint_settings_reach_the_secret_bootstrap(self):
        root = SCRIPT.parents[1]
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}
        env.update(self.values, KOMODO_DATABASE_USERNAME="fixture", KOMODO_DATABASE_PASSWORD="fixture",
                   KOMODO_INIT_ADMIN_USERNAME="fixture", KOMODO_INIT_ADMIN_PASSWORD="fixture",
                   KOMODO_WEBHOOK_SECRET="fixture", ENTRYPOINT_ACME_EMAIL="acme-fixture@example.invalid",
                   ENTRYPOINT_LAN_IP="192.168.9.8")
        rendered = subprocess.check_output(
            ["docker", "compose", "--env-file", "bootstrap.env.example", "-f", "docker-compose.yml",
             "config", "--format", "json"], cwd=root, env=env)
        settings = json.loads(rendered)["services"]["secret-bootstrap"]["environment"]
        secrets = bootstrap.core_config(settings)["secrets"]
        for key in ("ENTRYPOINT_LAN_IP", "ENTRYPOINT_ACME_EMAIL"):
            self.assertEqual(json.loads(secrets[key]), env[key])

    def test_manual_entrypoint_checks_the_effective_compose_binding(self):
        env_file = self.folder / "entrypoint.env"
        command = [sys.executable, str(SCRIPT.with_name("deploy_entrypoint.py")), "--env-file", str(env_file)]
        env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ}

        def preflight(value, **overrides):
            env_file.write_text(f"ENTRYPOINT_LAN_IP={value}\nENTRYPOINT_ACME_EMAIL=acme-fixture@example.invalid\n")
            return subprocess.run(command, env={**env, **overrides}, text=True, capture_output=True)

        valid = preflight("192.168.9.8")
        self.assertEqual(valid.returncode, 0, valid.stderr)
        for invalid in ("0.0.0.0", "127.0.0.1", "203.0.113.1", "10.77.77.2", "10.2.0.1"):
            with self.subTest(address=invalid):
                result = preflight("192.168.9.8", ENTRYPOINT_LAN_IP=invalid)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ENTRYPOINT_LAN_IP", result.stderr)
        self.assertNotEqual(preflight("0.0.0.0").returncode, 0)
        self.assertEqual(preflight("0.0.0.0", ENTRYPOINT_LAN_IP="172.21.15.8").returncode, 0)

    def test_native_alerter_url_is_preserved_without_stack_env_quoting(self):
        url = "https://example.invalid/api/webhooks/fixture/literal$token?wait=true"
        values = dict(self.values, KOMODO_DISCORD_WEBHOOK_URL=url)
        code, stdout, stderr = self.run_bootstrap(values)
        self.assertEqual(code, 0, stderr)
        self.assertNotIn(url, stdout + stderr)
        self.assertEqual(json.loads(self.output.read_text())["secrets"]["KOMODO_DISCORD_WEBHOOK_URL"], url)
        self.assertEqual(self.run_bootstrap(self.values)[0], 0)
        self.assertEqual(json.loads(self.output.read_text())["secrets"]["KOMODO_DISCORD_WEBHOOK_URL"], '')

    def test_failed_atomic_replace_preserves_previous_config_and_cleans_up(self):
        bootstrap.write_config(bootstrap.core_config(self.values), self.output)
        previous = self.output.read_bytes()
        with patch.object(bootstrap.os, "replace", side_effect=OSError("write failed")):
            code, _, stderr = self.run_bootstrap(self.values)
        self.assertEqual(code, 1)
        self.assertIn("volume permissions", stderr)
        self.assertEqual(self.output.read_bytes(), previous)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is required")
    def test_webhook_source_selection_in_private_bootstrap_file(self):
        root = SCRIPT.parents[1]
        env_file = self.folder / "bootstrap.env"
        settings = (root / "bootstrap.env.example").read_text()
        process = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "TMPDIR")}
        self.assertNotIn("KOMODO_JWT_SECRET", settings)
        for name in ("KOMODO_DATABASE_USERNAME", "KOMODO_DATABASE_PASSWORD",
                     "KOMODO_INIT_ADMIN_USERNAME", "KOMODO_INIT_ADMIN_PASSWORD", *bootstrap.REQUIRED):
            process[name] = "fixture"
        def render(extra):
            env_file.write_text(settings + "\n" + extra)
            return subprocess.run(["docker", "compose", "--env-file", str(env_file), "config", "--format", "json"],
                                  cwd=root, env=process, text=True, capture_output=True)

        self.assertNotEqual(render("").returncode, 0)
        legacy = render("KOMODO_WEBHOOK_SECRET='special$ # fixture'")
        self.assertEqual(legacy.returncode, 0, legacy.stderr)
        direct = json.loads(legacy.stdout)["services"]["control-plane"]["environment"]
        self.assertFalse(any(key.startswith("KOMODO_JWT_SECRET") for key in direct))
        self.assertEqual(direct["KOMODO_WEBHOOK_SECRET"].replace("$$", "$"), "special$ # fixture")
        site_env = self.folder / "site.env"
        site_env.write_text("SITE_SETTING=preserve-this-value\n")
        site = self.folder / "site.json"
        site.write_text(json.dumps({"services": {"control-plane": {"env_file": [str(site_env)]}}}))
        for leftover in ("", "KOMODO_WEBHOOK_SECRET=must-never-reach-Core\n"):
            selected = render(leftover + f"COMPOSE_FILE=docker-compose.yml:docker-compose.openbao.yml:{site}")
            self.assertEqual(selected.returncode, 0, selected.stderr)
            services = json.loads(selected.stdout)["services"]
            self.assertIn("webhook-agent", services)
            self.assertIn("session-agent", services)
            self.assertNotIn("must-never-reach-Core", selected.stdout)
            core = services["control-plane"]["environment"]
            self.assertEqual(core["SITE_SETTING"], "preserve-this-value")
            self.assertFalse(any(key.startswith("KOMODO_JWT_SECRET") for key in core))
            self.assertNotIn("KOMODO_WEBHOOK_SECRET", core)
            self.assertEqual(core["KOMODO_WEBHOOK_SECRET_FILE"], "/run/komodo-webhook/signing-secret")

    @unittest.skipUnless(shutil.which("docker"), "Docker Compose CLI is required")
    def test_special_characters_survive_compose_bootstrap_and_stack_env(self):
        # These are fixtures only. No daemon or containers are needed.
        values = dict(
            self.values,
            GRAFANA_ADMIN_USER="space # quote' double\" slash\\ ž🔑",
            GRAFANA_ADMIN_PASSWORD="literal${UNSET}$$\\'\"#=ends\\",
            ENTRYPOINT_ACME_EMAIL="acme+fixture@example.invalid",
            PLEX_CLAIM="claim-test-only",
            GRAFANA_DISCORD_WEBHOOK_URL="https://example.invalid/literal$token",
        )
        compose = self.folder / "compose.yml"
        compose.write_text("services:\n  check:\n    image: busybox\n")
        env_file = self.folder / "check.env"
        process_env = {name: value for name, value in os.environ.items()
                       if name not in values and not name.startswith("COMPOSE_")}

        def resolve(contents):
            env_file.write_text(contents, encoding="utf-8")
            result = subprocess.run(
                ["docker", "compose", "--project-name", "bootstrap-tests",
                 "--env-file", str(env_file), "-f", str(compose),
                 "config", "--environment"],
                env=process_env, text=True, capture_output=True, check=True,
            )
            return dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)

        # First parse the Pi's bootstrap file using Compose's dotenv syntax.
        source = "\n".join(name + "=" + json.dumps(value, ensure_ascii=False).replace("$", "$$")
                           for name, value in values.items())
        resolved = resolve(source)
        self.assertEqual({name: resolved[name] for name in values}, values)

        # Komodo preserves the generated quotes when substituting [[NAME]].
        config = bootstrap.core_config(resolved)
        interpolated = "\n".join(name + "=" + value
                                 for name, value in config["secrets"].items()
                                 if name not in bootstrap.RAW_OPTIONAL)
        # Its key/value parser removes inline comments even inside quotes.
        written = "\n".join(line.split(" #", 1)[0].strip()
                            for line in interpolated.splitlines())
        process_env["KOMODO_BOOTSTRAP_EMPTY"] = "must-not-appear-in-the-password"
        deployed = resolve(written)
        self.assertEqual({name: deployed[name] for name in values}, values)


if __name__ == "__main__":
    unittest.main()
