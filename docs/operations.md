# Operational alerts and validation

The repository provides optional Discord delivery for Komodo and Grafana, an
external HTTP check in GitHub Actions, and configuration CI. Delivery and the
scheduled HTTP check are disabled until you supply their private settings.
No notification account is required to deploy the default configuration.

## What is monitored

| Source | Signals | Default |
| --- | --- | --- |
| Komodo | Failed deployment/backup Procedures, failed Actions/builds, Stack/container state changes, Periphery disconnects, CPU/memory pressure, disk pressure, version mismatch | Alerts visible in Komodo; Discord Alerter disabled |
| Grafana | Repeated container errors, fatal/panic logs, silence in Docker log ingestion | Rules evaluate; receiver `empty` has no integrations |
| GitHub Actions | Public endpoint returns HTTP 200 and expected page text | Scheduled job skipped until enabled |

`komodo/servers.toml` manages the existing `home-server` Server. It enables
statistics and health alerts, with disk warning at **80%** and critical at
**90%** usage. CPU/memory thresholds retain their existing Komodo settings.
Keep `KOMODO_FIRST_SERVER_NAME=home-server`, as required by the Stack definitions.
Connection keys are not declared in TOML and stay in Komodo's server metadata.
Verify the disks reported under **Servers → home-server** include the storage
you use; Periphery can only alert on mounts it can see.

The `home-server-discord` Alerter subscribes to operational failures and host
health across resources. Both managed Procedures already have failure alerts
enabled. A failed deployment inside `home-server-deploy` therefore generates a
Procedure failure; container/Stack state changes cover runtime health.

Core and Grafana cannot send alerts when the entire Pi or its internet
connection is down. The external HTTP check covers availability from outside
the Pi; it cannot distinguish a Pi outage from a tunnel or ISP failure.

## Optional Discord setup

Discord is a supported starting point; you can leave it disabled while choosing
a notification service. To enable it:

1. Create a channel webhook using Discord's
   [webhook instructions](https://support.discord.com/hc/en-us/articles/228383668-Intro-to-Webhooks).
   Two webhooks allow separate names for Komodo and Grafana; using the same
   webhook for both also works.
2. Put the URLs in the Pi's private `/srv/komodo/bootstrap.env`, never in Git:

   ```dotenv
   KOMODO_DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/your-id/your-token
   GRAFANA_DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/your-id/your-token
   ```

   These optional values must be single-line. The bootstrap renderer stores
   Komodo's URL as a native Core secret and prepares Grafana's URL for the
   generated Stack environment. Remove any UI Variables with the same names,
   because they override Core secrets.
3. Update the Pi's checkout and run from the repository root:

   ```sh
   docker compose --env-file /srv/komodo/bootstrap.env up -d
   ```

   This loads the updated secret renderer and restarts Core after the bootstrap
   configuration is prepared. Do this before syncing the new Stack definition,
   including when leaving notification URLs empty.
4. In Git, set `enabled = true` in `komodo/alerters.toml`. In the **observability**
   block of `komodo/stacks.toml`, change the Compose file list to:

   ```toml
   file_paths = ["docker-compose.yml", "docker-compose.discord.yml"]
   ```

   Commit and push those changes, then run the `home-server-deploy` Procedure.
   If its push webhook already runs deployments, wait for that run instead.
   The overlay requires a nonempty Grafana webhook URL and provisions its
   contact point from `grafana/notifications/discord.json`.
5. In Komodo, open **Alerters → home-server-discord** and use **Test**. In Grafana,
   open **Alerting → Contact points → home-server-discord** and send a test.
   Confirm both messages arrive in the intended channel. Check that the three
   Grafana rules select `home-server-discord` and that Komodo shows `home-server`
   connected with current disk statistics.

For manual observability deployments, put `GRAFANA_DISCORD_WEBHOOK_URL` in the
private `stacks/observability/.env`, then use both Compose files:

```sh
docker compose --env-file stacks/observability/.env \
  -f stacks/observability/docker-compose.yml \
  -f stacks/observability/docker-compose.discord.yml up -d
```

Grafana expands the receiver name and webhook URL from container environment
variables during [file provisioning](https://grafana.com/docs/grafana/latest/alerting/set-up/provision-alerting-resources/file-provisioning/).
The existing notification policy tree is preserved. Rule annotations still use
Grafana's alert templates. Keep the `empty` contact point without integrations.

To disable delivery, set the Komodo Alerter back to `enabled = false`, remove
the Discord overlay from the observability file list, then sync and redeploy.
Grafana's rules return to `empty`; an old Discord contact point may remain in
its database but is no longer selected by these rules. To rotate URLs, update
the private bootstrap file, rerun root `up -d`, and manually redeploy observability
so its generated environment is refreshed. Secrets changed outside Git do not
trigger `DeployStackIfChanged`.

## Optional external availability check

After these workflows are on `main`, configure the repository under
**Settings → Secrets and variables → Actions**:

| Setting | Type | Value |
| --- | --- | --- |
| `AVAILABILITY_URL` | Repository secret | Public entrypoint URL, reachable without login |
| `AVAILABILITY_EXPECTED_TEXT` | Repository variable | A stable phrase from the healthy landing page, for example `Raspberry Pi services` |
| `AVAILABILITY_ENABLED` | Repository variable | `true` to enable scheduled checks; absent or `false` disables them |

The portable private-access setup has no public landing page. Keep
`AVAILABILITY_ENABLED` absent or `false` for that setup; this optional check
applies only if you deliberately restore a public landing page.

For such a public deployment, use the landing page that ngrok forwards to Traefik. This needs no new
ingress route. The expected text must match your customized page and should
not appear in a generic tunnel error or login page. The check skips ngrok's
browser warning and follows redirects, but still requires the final page's
status and text to match. It never prints the configured URL.

Open **Actions → Public availability → Run workflow** to verify the settings.
Manual runs always check, even while the scheduled job is disabled. Confirm a
failure run also reaches you: enable GitHub Actions notifications in your
account's [notification settings](https://github.com/settings/notifications),
and temporarily set an incorrect expected phrase for one manual run before
restoring it. No Discord webhook is used by this workflow.

Scheduled checks run every 15 minutes and retry failures three times with a
10-second request timeout and 10-second pauses. GitHub schedules can be delayed;
this is a basic external check, not a guaranteed response time. Public-repository
schedules can be disabled after 60 days of inactivity, and private repositories
use Actions minutes. See GitHub's
[schedule behavior](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
If you later need faster detection or recovery notifications, configure a
dedicated uptime service against the same URL and expected text.

## CI and local verification

`.github/workflows/validate.yml` runs on pull requests, pushes to `main`, and
manual dispatch. It parses all Komodo TOML and stack JSON, checks resource/file/
service/secret references, and renders the production Compose projects, overlays,
and OpenBao smoke fixture with dummy credentials. It checks image tags and
SHA-256 digests, the paired Komodo release and the shared OpenBao pin.
On the Linux runner it exercises the host's Proton firewall in temporary network
namespaces, including a continuous UDP peer during a same-port Seedbox replacement.
To run that check locally on Linux with iproute2, ping, iptables and nftables
installed, run `sudo python3 host/portable/test_network.py`.
It runs unit tests and six isolated Docker smoke suites:

- Management readiness, network isolation, native alert delivery, and backup/restore.
- OpenBao Git deployment through Komodo, scheduled least-privilege snapshots, restore to an isolated vault, and PostgreSQL credential expiry.
- Grafana rules and dashboards with the default empty receiver.
- The same Grafana rules with the Discord overlay, checking actual delivery to
  a local receiver after a synthetic fatal log.
- Public webhook routing and private Seedbox access, including fresh authenticated browser access, stock upload and inspection, seeding after restart, blocked hosts and paths, and independent Plex availability.
- MyAnonamouse authorization, rejected and accepted recovery work, cookie and username rotation, tracker timing, writer ordering, and restart behavior against isolated local fixtures.

CI uses no repository secrets, production volumes, or actual Discord webhooks.
The action dependency is pinned to a commit. Local equivalents require
**Python 3.11+** and **Docker Compose 2.33.1+**, with Docker running for smoke tests:

```sh
python3 scripts/validate_config.py
python3 -m unittest discover -s tests -v
python3 tests/smoke_management.py
python3 tests/smoke_openbao.py
python3 stacks/observability/tests/smoke.py
python3 stacks/observability/tests/smoke.py --discord
python3 tests/smoke_private_access.py
python3 -m unittest discover -s services/seedbox/tests -v
python3 services/seedbox/tests/smoke_mam.py
```

Both suites generate an ephemeral certificate with OpenSSL, point the three HTTPS names at loopback and exclude external certificate requests. For both Seedbox browser suites, install the Playwright and torf versions in the CI workflow and use its Chrome browser channel. Run `python3 services/seedbox/tests/smoke_seedbox_access.py`. It starts the current independent media stack and a new Seedbox profile with disposable volumes and loopback-only browser ports. It verifies anonymous access is denied, the authenticated torrent list starts empty, browser upload and inspection work, completed files keep seeding after restart with matching checksums, and Plex stays available while the torrent client is stopped and restarted. No previous release checkout or pre-v1 configuration is needed.

The Komodo push webhook can deploy as soon as `main` advances. The
[main branch ruleset](../.github/rulesets/main.json) requires a pull request,
resolved review threads, and all seven validation and smoke checks against current
`main` before merging. The scheduled availability check runs separately.

The management and OpenBao smoke jobs use Ubuntu 22.04's Linux 6.8 kernel.
This runner was selected because the pre-upgrade MongoDB 8.0.34 image rejected newer kernels.
See [MongoDB's kernel compatibility issue](https://jira.mongodb.org/browse/SERVER-121912).
Revisit that runner choice before Ubuntu 22.04's hosted-runner retirement.

## GitHub repository settings

Julius reviews agent changes and authorizes merges. Agents that use his GitHub
login also author PRs as him. GitHub prevents authors from approving their own
PRs, so the ruleset uses zero required approvals. For a PR opened under his
login, Julius records his decision by merging or explicitly directing the agent
to merge. For other authors, `.github/CODEOWNERS` requests his review when a PR
is ready for review.

To enforce an independent approval later, have agents open PRs under a
separate identity without repository administration or ruleset bypass access.
Verify Julius can approve a PR from that identity before enabling one required
approval. PRs he authors himself would then need a second reviewer.

From a reviewed checkout, an administrator with an authenticated GitHub CLI can
apply the policy and read the settings back. The target is fixed to
`jrudavicius/home-server`.

```sh
python3 scripts/configure_github.py --apply
```

Run `python3 scripts/configure_github.py` for a read-only check. The script creates
`Protect main` if missing and checks its effective rules. If the named ruleset
has drifted, compare it with `.github/rulesets/main.json` in
[repository rulesets](https://github.com/jrudavicius/home-server/settings/rules).
Review any differences before updating it. When renaming a required check,
publish the new job name on a PR before switching the live requirement.

For the MyAnonamouse rollout, confirm that `Smoke: myanonamouse` has passed on
the PR. Add that exact GitHub Actions check to the existing `Protect main`
ruleset, keeping all six prior checks. Verify the seven required contexts
against the reviewed JSON before merging. The configuration script reports
drift in an existing ruleset and leaves it for the administrator to reconcile.

| Area | Policy applied by the script |
| --- | --- |
| Main branch | PRs, up-to-date CI, all seven checks from GitHub Actions, resolved review threads, force-push and deletion protection, zero bypass actors |
| Merges | Squash merges, manual merge decisions, an update-branch button and automatic deletion of merged head branches |
| Actions | Full-length action SHAs, read-only workflow token by default, workflow approvals of PRs disabled, maintainer approval before running fork PR workflows from outside contributors |
| Repository security | Secret scanning, push protection, Dependabot alerts and eligible security fixes, private vulnerability reports |

For code scanning, review the repository's existing CodeQL setup in
[Advanced Security](https://github.com/jrudavicius/home-server/settings/security_analysis).
For a new setup, select **CodeQL → Default**, enable **Python** and **GitHub
Actions**, and verify a successful scan in Actions. If advanced setup already
runs, check its coverage there. Switching to default setup disables existing
advanced CodeQL workflows. [GitHub's CodeQL setup guide](https://docs.github.com/en/code-security/how-tos/find-and-fix-code-vulnerabilities/configure-code-scanning/configure-code-scanning)

Dependabot version updates begin when `.github/dependabot.yml` lands on the
default branch. For Compose images, review the upstream release and security
advisories and verify the ARM64 index as described in the
[image update procedure](../README.md#image-versions-and-updates).
