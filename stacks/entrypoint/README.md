# Private HTTPS

| URL | Private destination |
| --- | --- |
| `https://homewherever.duckdns.org/` | Landing page |
| `https://seedbox.homewherever.duckdns.org/` | Stock UI at `/web/`, guarded RPC at `/rpc` |
| `https://seedbox.homewherever.duckdns.org/mam/` | Authenticated MaM status |
| `https://mousehole.homewherever.duckdns.org/web/` | Mousehole dashboard with its own login |

The Pi answers these three names on home Wi-Fi and Netcup. Keep the public A
and AAAA records empty. Do not run a dynamic IP updater or open router ports.
The dedicated Duck DNS registration covers the three names. Reserve
`drive.homewherever.duckdns.org` for [Personal Drive](../../docs/personal-drive-v1-technical-design.md#private-access-and-the-drive-name).
There is no Drive DNS answer or router in this rollout. The public GitHub
webhook stays on its separate Netcup listener.

## Before cutover

Arrange the window in [#28](https://github.com/jrudavicius/home-server/issues/28).
Keep automated deployment paused. Save the current stack revisions, Core
configuration, private DNS files and dashboard settings in restricted storage.
Verify independent SSH sessions on both networks and a way to undo the change
from the Pi. Confirm both private addresses belong to the Pi, TCP 443 is free,
the host guard is active and traffic to `10.2.0.1` uses `wg-proton`.
The procedure needs no change to the shared VPN or peer forwarding.

Set `ENTRYPOINT_LAN_IP` to the current Pi LAN IPv4 and `ENTRYPOINT_ACME_EMAIL`
to a working account email in the private bootstrap environment for Komodo
or in this stack's private `.env` for manual Compose. Use the same email for
the staging run below. It is sent to the certificate authority and visible
to Docker administrators in the proxy command. Keep it out of Git and
shared diagnostics.

Use the example's loopback address only to render configuration. For local
browser tests use the [disposable HTTPS fixtures](../../docs/operations.md#ci-and-local-verification).
On moving networks, update the binding and DNS together. For Komodo,
render the Core configuration with the reviewed secret-bootstrap service
and restart only Core. Keep the deployed
database and OpenBao overlay intact. Verify the resulting entrypoint environment
before deployment. Both settings are required by the proxy and optional for
standalone recovery of Core.

## Certificate preparation

One Traefik resolver requests the base name and `*.homewherever.duckdns.org`
on the same order. A [wildcard covers one label](https://www.rfc-editor.org/rfc/rfc9525.html#section-6.3).
[Duck DNS shares a TXT record](https://www.duckdns.org/spec.jsp) across the names.
The pinned [lego provider](https://github.com/go-acme/lego/blob/v4.19.2/providers/dns/duckdns/duckdns.go)
runs challenges sequentially. Run only one issuer at a time. The proxy uses
Proton DNS directly for public validation, independent of the private records.
The base name and wildcard appear in public certificate logs.

On the Pi, provision restricted directories and a new token file from a
trusted terminal. The token can change all records in the dedicated account.
Keep a recovery copy off the Pi. Never put its value in Git, an environment
file, a shell command, or a ticket. Skip the creation step for existing files.

```sh
sudo install -d -m 0700 /srv/server/secrets/entrypoint /srv/server/config/entrypoint/acme
sudo python3 -I -B -c '
import getpass, os, sys, warnings
warnings.simplefilter("error", getpass.GetPassWarning)
os.umask(0o077)
if not sys.stdin.isatty():
    sys.exit("Use an interactive terminal")
value = getpass.getpass("Duck DNS token (hidden): ").strip()
if not value or any(c.isspace() for c in value):
    sys.exit("Invalid input")
with open("/srv/server/secrets/entrypoint/duckdns", "x") as output:
    output.write(value)
'
```

Verify the root-owned token is mode `0600` and mounted read-only. Protect
`/srv/server/config/entrypoint/acme/acme.json` the same way. Traefik creates
the file on first use. Never print its contents. Recreate the proxy after
atomic token replacement. The [pinned Duck DNS client](https://github.com/go-acme/lego/blob/v4.19.2/providers/dns/duckdns/internal/client.go#L52-L76)
can include a token in error text, so the proxy suppresses nonfatal logs
and Docker log collection. Check certificate validity directly.

For the first issuance, test the exact names against [Let's Encrypt staging](https://letsencrypt.org/docs/staging-environment/)
before the production switch. From this directory use a restricted `.env`
with both settings above, including when preparing a Komodo deployment.
With the external network present, the [staging overlay](docker-compose.staging.yml)
publishes only a loopback port and writes to `staging.json`. Do not enter
credentials on the staging site.

```sh
docker compose -f docker-compose.yml -f docker-compose.staging.yml \
  run --rm --no-deps --service-ports reverse-proxy
```

Allow for DNS propagation. In another Pi terminal use
`openssl s_client -connect 127.0.0.1:18443 -servername homewherever.duckdns.org </dev/null 2>/dev/null | openssl x509 -noout -issuer -dates -ext subjectAltName`.
Check for the staging issuer and both names. Stop the one-off proxy and
confirm it is gone before production issuance. If issuance fails, check
the clock, file modes, outbound DNS and provider availability. Keep the
token out of diagnostics and propagation checks enabled.

### Verify ACME account reuse

[Traefik 3.1.7](https://github.com/traefik/traefik/blob/v3.1.7/pkg/provider/acme/provider.go#L305-L319)
creates a new account when it needs an ACME client and the saved email is
empty. Retain both mode `0600` stores across restarts. For each resolver,
record the registration fingerprint privately after its first successful
order. Repeat after a restart **and** the next order or renewal. A cached
certificate alone cannot confirm reuse. The fingerprint must match for that
resolver. Never delete a certificate or force production issuance to test this.

```sh
# For production use "private acme.json" in place of "staging staging.json".
sudo python3 -I -B - staging staging.json <<'PY'
import hashlib, json, pathlib, sys
resolver, filename = sys.argv[1:]
with (pathlib.Path("/srv/server/config/entrypoint/acme") / filename).open() as store:
    account = json.load(store)[resolver]["Account"]
uri = account["Registration"]["uri"]
if not account.get("Email") or not uri:
    sys.exit("Incomplete ACME registration")
print(resolver, hashlib.sha256(uri.encode()).hexdigest())
PY
```

## DNS and deployment

On a new Pi, [provision the private DNS service](private-dns.md) first.
For an existing service, preserve its LAN and Netcup listener restrictions,
firewall, local `home.arpa` zone and Proton upstream. Add
`local=/homewherever.duckdns.org/` once to `/etc/seedbox-private-dns/dnsmasq.conf`
so unlisted names in this zone stay local.

On both paths, put these rows in `/etc/seedbox-private-dns/hosts`, substituting
the current Pi LAN address. Replace the old two Mousehole rows on upgrade.
Keep unrelated entries intact.

```text
<LAN-IPv4> homewherever.duckdns.org seedbox.homewherever.duckdns.org mousehole.homewherever.duckdns.org
10.77.77.2 homewherever.duckdns.org seedbox.homewherever.duckdns.org mousehole.homewherever.duckdns.org
```

Check with
`sudo /usr/sbin/dnsmasq --test --conf-file=/etc/seedbox-private-dns/dnsmasq.conf`
and run `sudo systemctl enable --now seedbox-private-dns.service` on first install
or `sudo systemctl restart seedbox-private-dns.service` on upgrade. A restart
briefly interrupts DNS for opted-in clients. [Verify both networks](private-dns.md#verify-the-answers)
before switching the owner's devices. Leave router DHCP unchanged.

### Deploy both projects

For an upgrade, record the container IDs of `entrypoint-landing-page` and
`seedbox-mam-recovery` before changing revisions. Both read bind-mounted files
only at startup. The `browser-routes` labels change the Compose configuration in
both directions so a normal deployment recreates them even when Komodo
selects a full deploy. Keep the current torrent profile, downloaded content,
Mousehole state and recovery database. The proxy, transfers and updater may
be interrupted briefly. The owner handles all live MaM activity.

- **Komodo.** Sync the reviewed resources and inspect the planned changes.
  Shared TOML inputs can mark unrelated stacks for redeployment. Deploy
  `entrypoint` first, verify the HTTPS listener, then have the owner deploy
  `seedbox`. Include `landing-page` and `mam-recovery` in their respective stacks.
- **Manual Compose.** From the reviewed repository root run
  `python3 scripts/deploy_entrypoint.py --deploy`. Without `--deploy` it
  only checks the rendered bindings. This command applies the same LAN
  address check as Komodo, including any shell override of the private
  `.env` file. A direct `docker compose up` skips the check.
  Verify HTTPS, then have the owner run `docker compose up -d` in
  `services/seedbox` with the existing mounts and credentials.

After an upgrade compare the two container IDs with the saved IDs. Stop if
either was reused. On every install check the rendered **Seedbox** and **MaM authorization**
links against the table above. Require a sign-in challenge on `/mam/` and
HTTP 200 with the status page after signing in.

## Verification and rollback

- From each private network verify all three names with the system trust store.
  For each hostname run `openssl s_client -verify_return_error -verify_hostname "$name" -connect "$name:443" -servername "$name" </dev/null`.
  Require a trusted chain and a matching certificate. Record issuer, serial
  and expiry. Check again after automatic renewal for a new serial, a later
  expiry and continued empty public A/AAAA. An initial issue is not a renewal.
- Follow the [device tests](../../services/seedbox/README.md#live-checks-for-28)
  with the Mac and iPhone. Use a fresh Safari tab with Private Relay enabled
  and verify styles and fresh state. Do not bypass a certificate warning.
  Check the retired HTTP and direct routes, wrong service names, the
  webhook restriction and access loss when Netcup disconnects away.
  The other landing-page cards keep their existing HTTP destinations.
- If checks fail, pause rollout. Record both IDs again before reverting.
  Restore the saved entrypoint and Seedbox
  revisions together with their previous Core settings, DNS files and
  dashboard origin. Redeploy the complete `entrypoint` project, verify the old
  HTTP listener, then have the owner redeploy the complete `seedbox` project.
  Confirm both IDs change again, the links return to
  `/seedbox/` and `/seedbox/mam/`, and anonymous status requests return 401.
  Verify authenticated status from an isolated fixture with synthetic credentials.
  Reload the private resolver, check SSH, private routing, seeding and the peer lease.
  A rollback to HTTP removes browser encryption. Avoid entering passwords
  over HTTP. Preserve the certificate store for retry and the original #28
  evidence. Leave public DNS addresses empty and keep the VPN guard active.
