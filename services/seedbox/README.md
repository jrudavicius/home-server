# Seedbox

Open **Seedbox** on the private Home Server landing page. The card opens `/seedbox/` on the same host and port. Sign in to the torrent client to add a torrent file or inspect a transfer. Completed downloads stay on the Home Server and keep seeding until the owner stops them. [Product requirements](prd.md) · [V1 technical design](v1-technical-design.md)

| Task | Files |
| --- | --- |
| Provision MaM authorization, repair the session or roll back | [MaM owner runbook and live acceptance for #28](mam/README.md) |
| Deploy the `seedbox` project | [Compose](docker-compose.yml), [example environment](.env.example), [torrent client startup](start.sh) |
| Verify the service | [Fresh browser access and seeding](tests/smoke_seedbox_access.py), [Compose network checks](tests/test_seedbox_network.py), [disposable fixtures and seeding check](tests/fixtures/) |
| Deploy through Komodo | [Stack definitions](../../komodo/stacks.toml), [deployment procedure](../../komodo/procedures.toml), [mounts and Proton DNS](../../komodo/variables.toml) |
| Trace browser and torrent traffic | [Landing page](../../stacks/entrypoint/entrypoint/index.html.template), [Traefik routes](../../stacks/entrypoint/traefik/dynamic.yml), [host firewall](../../host/portable/network.py), [network setup](../../host/portable/README.md) |
| Run CI | [Workflow](../../.github/workflows/validate.yml), [local checks](../../docs/operations.md#ci-and-local-verification) |

## Provision and deploy v1

The live installation uses earlier names. Before deploying this version, provision the v1 settings below. There are no pre-v1 aliases or profile migration steps. The password file is separate from the writable client profile. [Naming contract](v1-technical-design.md#v1-naming)

| Setting | Default or source |
| --- | --- |
| `TORRENT_CLIENT_USERNAME` | Owner username in the private root `bootstrap.env`; rendered as a Komodo Core secret |
| `TORRENT_CLIENT_CONFIG_PATH` | Empty initial profile directory at `/srv/server/config/torrent-client` |
| `TORRENT_CLIENT_USER_PASSWORD_FILE` | Restricted password file at `/srv/server/secrets/torrent-client/torrent_client_user_password.txt` |
| `TORRENT_CLIENT_DNS` | Proton tunnel resolver, default `10.2.0.1` |
| `TORRENT_CLIENT_PEER_PORT` | `51413`; no host port is published |
| `ENTRYPOINT_BLOCKED_HOST` | Additional private-proxy hostname to reject, default `transmission.home.arpa`; the default hostname is always rejected |
| `SEEDBOX_PATH` | Data HDD directory, default `/srv/storage/seedbox` |

1. Arrange the deployment window in [#28](https://github.com/jrudavicius/home-server/issues/28). A push to `main` can trigger `home-server-deploy`, so keep that trigger paused until the v1 configuration is provisioned. Finish any active deployment before preparing the reviewed revision. Merge and live deployment require the owner's explicit instruction.
2. Prepare and verify the [data HDD and download directories](v1-technical-design.md#prepare-the-seedbox-directories), the empty profile directory, and the password file. Set `TORRENT_CLIENT_USERNAME` in `/srv/komodo/bootstrap.env`. Keep the password file outside both the checkout and profile, readable by the deployment account, container root and the recovery worker's UID/GID 1000 through its restricted file mount. Compose mounts it read-only at `/run/secrets/torrent_client_user_password`.
3. Install and verify the [host Proton guard](../../host/portable/README.md), including denial before the Proton route exists and after it is lost. Provision the external `seedbox_vpn` bridge with IPv6 disabled. Do not start the torrent client before protection passes.
4. Complete the [MaM provisioning steps](mam/README.md#provision-in-the-28-window), including sole-updater confirmation, private DNS, credentials and persistent state. From the reviewed root configuration, run the documented [root bootstrap command](../../README.md#credential-setup) to render the new Core secret. Sync `home-server-resources` and verify the Seedbox paths, DNS, username reference, and entrypoint's blocked hostname. Deploy `entrypoint` first; it creates the internal, IPv6-disabled `seedbox_ui` bridge. Deploy `seedbox` next. The coordinated procedure already orders these stages.
5. For manual Compose deployment, populate private `.env` files from the entrypoint and Seedbox examples. Deploy `stacks/entrypoint/` first, then run `docker compose up -d` from `services/seedbox/`.
6. Confirm `seedbox-torrent-client` is the only running owner of its profile, has no published host port, uses `seedbox_vpn` for protected egress and `seedbox_ui` for the private proxy, and receives Proton DNS with IPv6 disabled. Complete the live checks below before resuming the deployment trigger.

## Deployment impact

This version requires the new bootstrap username key, Komodo settings, profile and password paths, and network names before deployment. Missing required settings fail configuration; an empty username or password also prevents daemon startup. The initial profile starts with an empty torrent list; this implementation does not transfer pre-v1 state.

Root bootstrap changes reload Core secrets. Entrypoint and the torrent client are recreated for the network changes, interrupting their private browser access and torrent transfers during deployment. The shared Komodo TOML also triggers change detection for entrypoint, observability and media, so schedule a coordinated service window even though Plex remains independently deployable. The completed-content path and host VPN policy stay the same.

Historical acceptance records describe the configuration tested at the time. CI cannot establish live device reachability or Proton protection. After deployment, record the browser, seeding and Proton results in #28.

## Live checks for #28

- On the Mac and iPhone at home, disconnect Netcup, open the landing page at the Pi’s LAN address and follow **Seedbox**. In a fresh browser session, verify the sign-in challenge, refresh the list, upload a torrent and open its inspector. The URL and asset/RPC requests must stay on the same host and port under `/seedbox/`.
- Repeat on both devices from away over Netcup at `http://10.77.77.2/seedbox/`. Disconnect Netcup while signed in. Verify the sign-in page is unreachable and a fresh torrent-list POST fails. Use a new request to distinguish loss of access from data already visible in a tab.
- Test both `transmission.home.arpa` and `ENTRYPOINT_BLOCKED_HOST`, port `9091`, `/transmission/web/` and `/transmission/rpc` at home and over Netcup. With a valid owner login, also try `/seedbox/web/` and `/seedbox/rpc` on both blocked hostnames. All restricted routes must refuse access without redirecting. Verify the other landing-page services and the existing public webhook boundary. Record device results, seeding checks and live traffic observations in [#28](https://github.com/jrudavicius/home-server/issues/28). [Full seeding and VPN acceptance scenarios](v1-technical-design.md#ci-coverage-and-home-server-acceptance)
