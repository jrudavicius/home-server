# Seedbox v1 Technical Design

The Seedbox PRD defines the v1 requirements. The dedicated `seedbox` stack and browser route are tracked in #77. Live device and privacy checks are tracked in #28. The naming contract below is implemented by [#81](https://github.com/jrudavicius/home-server/issues/81). The running deployment uses earlier names until v1 configuration is provisioned and explicitly deployed. Incoming peer connections and MaM authorization are planned additions described below; neither is implemented by this documentation change. [Seedbox PRD](prd.md) · [Implementation spec](https://github.com/jrudavicius/home-server/issues/14) · [Stack and route](https://github.com/jrudavicius/home-server/issues/77)

## Service directory and deployment

Use `services/seedbox/` for the Seedbox PRD, technical design, Compose and startup files, example configuration, SFTP setup, and service-specific tests and fixtures. Its README links to the shared Komodo, Traefik, landing-page, host firewall, and CI configuration. [Seedbox directory guide](README.md)

Name the Komodo stack and Compose project `seedbox`. Give the coordinated deployment procedure a separate Seedbox action after the entrypoint has created the internal UI network. Plex belongs to the `media` stack. The owner can deploy or stop the Seedbox independently. Use **Seedbox** as the service name in owner-facing labels and instructions. Refer to its role as the **torrent client** throughout the Seedbox implementation and documentation. Name Transmission when identifying the selected product or details specific to it, such as its image, version, product-specific settings, and integration behavior. [Komodo stacks](../../komodo/stacks.toml) · [Deployment procedure](../../komodo/procedures.toml)

The torrent client has one writable profile owner. Provision its v1 profile, credentials, networks, and downloaded-content paths before deployment. Plex remains available independently through `media`. [Pi deployment and acceptance](https://github.com/jrudavicius/home-server/issues/28)

## V1 naming

Use the following role-based names in code, configuration, tests and operational documentation. No aliases, data migration, or compatibility with pre-v1 deployment names are required. Preserve the literal names required by the selected software, including its image, binaries, RPC headers and internal routes.

| Purpose | V1 name or default |
| --- | --- |
| Owner username, supplied as a Komodo Core secret | `TORRENT_CLIENT_USERNAME` |
| Proton DNS server and peer port | `TORRENT_CLIENT_DNS`, `TORRENT_CLIENT_PEER_PORT` |
| Client profile path | `TORRENT_CLIENT_CONFIG_PATH`, default `/srv/server/config/torrent-client` |
| Owner password file | `TORRENT_CLIENT_USER_PASSWORD_FILE`, default `/srv/server/secrets/torrent-client/torrent_client_user_password.txt` |
| Compose secret and mounted secret path | `torrent_client_user_password`, `/run/secrets/torrent_client_user_password` |
| Protected egress and internal UI networks | `seedbox_vpn`, `seedbox_ui` |
| Additional hostname excluded by the private proxy | `ENTRYPOINT_BLOCKED_HOST`, default `transmission.home.arpa` |

Keep the password file outside the writable profile directory. Pre-v1 handover is not a requirement. Keep the existing private proxy host restrictions, authenticated browser path, and lack of a directly published browser/RPC port. A push to `main` can trigger deployment, so provision the new settings before a reviewed implementation is deployed.

## Selected torrent client

Use Transmission 4.1.4 and its built-in web interface. Add a torrent file through the standard upload dialog. Open the stock inspector for a single torrent to read its size, status, native per-torrent ratio, and other available details. [4.1.4 web interface guide](https://github.com/transmission/transmission/blob/4.1.4/docs/Web-Interface.md)

The Seedbox stack pins the following LinuxServer build. Its image index includes `linux/arm64` for the Raspberry Pi. [Seedbox Compose](docker-compose.yml) · [Transmission release](https://github.com/transmission/transmission/releases/tag/4.1.4) · [LinuxServer build](https://github.com/linuxserver/docker-transmission/releases/tag/4.1.4-r0-ls372) · [Published image index](https://github.com/linuxserver/docker-transmission/pkgs/container/transmission)

```text
lscr.io/linuxserver/transmission:4.1.4-r0-ls372@sha256:dcb8d17da64dbcdcb3662a3dbaa491d864d0f3eb6f8c0701244a25a61abf0da9
```

Komodo runs the Seedbox Compose file and restarts the torrent client when its startup script changes. The authenticated daemon on the Pi reported 4.1.4 on December 9. [Startup script](start.sh) · [Komodo stack](../../komodo/stacks.toml) · [Deployment record](https://github.com/jrudavicius/home-server/issues/28)

## Home and away access

The **Seedbox** card opens the relative URL `/seedbox/` on the private Home Server landing page. At home the Mac and iPhone use `http://<Pi-LAN-address>/seedbox/`. From away both use `http://10.77.77.2/seedbox/` over Netcup WireGuard. SFTP uses those same device routes to the Pi’s SSH service. Each device has its own WireGuard key and tunnel IPv4 address. [Private access on the Pi](../../host/portable/README.md#access-and-operation)

- On the Netcup gateway, register the iPhone’s public key with its assigned `/32` in that peer’s `AllowedIPs`. Allow forwarding from the iPhone to the Pi and established replies.
- On the Pi, append the iPhone’s `/32` to the Netcup peer’s `AllowedIPs` alongside the gateway and Mac entries. WireGuard then accepts packets from the iPhone through that peer, and NetworkManager’s `peer-routes=true` installs the return route. Add the iPhone’s address to the Pi’s management allowlist. [WireGuard peer routing](https://www.wireguard.com/#cryptokey-routing)
- On the iPhone, include the Pi’s `10.77.77.2/32` in the Netcup peer’s `AllowedIPs` so browser and SFTP traffic to the Pi use the tunnel.

Traefik serves the stock web interface, its assets, and its RPC requests under `/seedbox/` on the landing page’s private listener (default port 80). The browser keeps that host, port, and path prefix through sign-in, navigation, and refresh. Traefik can reach the torrent client’s daemon port on the internal UI bridge. The host does not publish that port. The proxy maps `/seedbox/` to the selected client’s `/transmission/` internal route; that upstream path remains product-specific. Continue to reject the default and configured blocked hostnames and the old direct browser and RPC paths. [Current proxy routes](../../stacks/entrypoint/traefik/dynamic.yml)

The torrent client authenticates the owner with its configured username and mounted password secret. Torrent egress uses the `seedbox_vpn` bridge, the Pi’s Proton tunnel, and Proton DNS. The host firewall blocks direct internet fallback, IPv6 is disabled for the torrent client, and the UI bridge has no internet gateway. [Seedbox Compose](docker-compose.yml) · [Host VPN guard](../../host/portable/README.md)

## Download directories and read-only SFTP

The Home Server’s data HDD is mounted at `STORAGE_PATH`, which defaults to `/srv/storage`. The Seedbox uses `SEEDBOX_PATH=${STORAGE_PATH}/seedbox`, giving it `/srv/storage/seedbox` on the Pi. The torrent client mounts that directory at `/downloads` and its `watch` subdirectory at `/watch`. [Compose mounts](docker-compose.yml)

| Use | Path in torrent client | Default path on the Pi |
| --- | --- | --- |
| Partial downloads | `/downloads/incomplete` | `/srv/storage/seedbox/incomplete` |
| Completed downloads, seeding, and copying | `/downloads/complete` | `/srv/storage/seedbox/complete` |
| Watched torrent files | `/watch` | `/srv/storage/seedbox/watch` |

The startup script creates missing download directories for the daemon’s UID and GID (both `1000`). Existing directories must already allow that identity to write. Each start sets the session’s incomplete and completed paths and disables the ratio and idle-time stopping limits. New torrents inherit both limits. The torrent client moves finished content to the completed directory and seeds the original there. [Transmission file locations and seeding settings](https://github.com/transmission/transmission/blob/4.1.4/docs/Editing-Configuration-Files.md)

Use a dedicated account on the Pi’s SSH service. Give the Mac and iPhone one SFTP key each and authorize both public keys on that account. Require public-key authentication, restrict the account to `internal-sftp -R`, and set `DisableForwarding yes` for this account. In a root-owned chroot, expose only `/srv/storage/seedbox/complete` through a read-only bind mount. The owner can copy a completed file while the torrent client continues seeding the same original through its writable download directory. [OpenSSH account restrictions](https://man.openbsd.org/sshd_config#ForceCommand) · [Read-only SFTP](https://man.openbsd.org/sftp-server#R) · [Pi SFTP setup](sftp/README.md)

### Prepare the Seedbox directories

Prepare the HDD before deploying the daemon and verify the mounted filesystem and directories. Schedule the implementation merge for the deployment window because a push to `main` can start Komodo’s deployment immediately. The commands verify the mounted filesystem and create missing Seedbox directories for the torrent client’s UID/GID 1000. Existing directories retain their ownership and permissions. [Deployment procedure](../../README.md#coordinated-deployments)

```sh
STORAGE_PATH=${STORAGE_PATH:-/srv/storage}
SEEDBOX_PATH=${SEEDBOX_PATH:-"$STORAGE_PATH/seedbox"}
findmnt --mountpoint "$STORAGE_PATH" --output TARGET,SOURCE,FSTYPE
sudo sh -ec '
  cd "$1"
  mountpoint -q . || { echo "Mount the data disk at $1 first" >&2; exit 1; }
  root=$(realpath -m --relative-to=. -- "$2")
  case "$root" in
    .|..|../*) echo "$2 must be under $1" >&2; exit 1 ;;
  esac
  device=$(stat -c %d .)
  # Check the nearest existing parent before creating a nested directory.
  parent=$root
  while [ ! -e "$parent" ]; do
    parent=$(dirname -- "$parent")
  done
  if [ "$(stat -Lc %d -- "$parent")" != "$device" ]; then
    echo "$2 is on another filesystem" >&2
    exit 1
  fi
  for dir in "$root" "$root/incomplete" "$root/complete" "$root/watch"; do
    if [ ! -e "$dir" ] && [ ! -L "$dir" ]; then
      install -d -o 1000 -g 1000 -m 0755 -- "$dir"
    fi
    if [ ! -d "$dir" ] || [ "$(stat -Lc %d -- "$dir")" != "$device" ]; then
      echo "$dir must be a directory on the data disk" >&2
      exit 1
    fi
  done
' sh "$STORAGE_PATH" "$SEEDBOX_PATH"
```

Create an empty directory at `TORRENT_CLIENT_CONFIG_PATH` for the initial profile and a separate password file at `TORRENT_CLIENT_USER_PASSWORD_FILE`. Compose requires the profile, Seedbox root and watch directories to exist. Set the username in the private bootstrap configuration and keep the password file outside the checkout with restricted access.

## CI coverage and Home Server acceptance

CI checks the protected bridge, UI isolation, Proton DNS, disabled IPv6 and the private landing-page listener. The existing private-access smoke test exercises the public webhook boundary. In issue #14, use the selected daemon image, disposable credentials, and a generated torrent file for the isolated CI checks below. Run all PRD scenarios on the upgraded Home Server. The connectivity checks in the planned section below must be added by their implementation issues. [CI workflow](../../.github/workflows/validate.yml) · [Compose network checks](tests/test_seedbox_network.py) · [PRD acceptance scenarios](prd.md#success-and-acceptance-criteria)

| PRD scenario | CI checks for issue #14 | Acceptance on the upgraded Home Server |
| --- | --- | --- |
| AC-ACCESS-01 | Follow the Seedbox card through Traefik. Verify the stock UI loads its assets, signs in, refreshes the list, and sends RPC requests under `/seedbox/`. Deny an anonymous list request, verify that the torrent client has no host-published port, and check the blocked hostnames and direct paths. | On the Mac and iPhone, follow the card at home with Netcup disconnected. Check the URL, sign in, and refresh the list. Repeat from away over Netcup. Disconnect while signed in and verify that both the sign-in page and a fresh list request are unreachable. Record the results in #28. |
| AC-ADD-01 | Submit the generated `.torrent` to the isolated daemon and verify it appears in the list. | Upload a seeded torrent file from the owner’s chosen tracker and confirm that tracker accepts an announce. In the default per-torrent view, read size, native torrent ratio, status, and other available details. Observe the transition from downloading to seeding and compare the ratio with the daemon in both phases as described below. |
| AC-FILE-01 | Verify that a new torrent inherits disabled ratio and idle-time stopping limits. Test the file account’s effective SSH configuration and access using the SFTP checks below. | Add a torrent with normal defaults and verify that neither stopping limit applies. Once complete, copy the same file to the Mac at home and the iPhone from away over Netcup. Match both checksums to the original and confirm seeding continues. Verify the deployed SFTP restrictions on both access paths as described below. Stop the torrent manually and confirm seeding stops. |
| AC-PRIV-01 | Keep the Compose network checks and run the [existing isolated firewall test](../../host/portable/test_network.py) in its temporary Linux network namespaces. | During a protected transfer, verify peer, tracker, and torrent DNS traffic on Proton. Observe the ordinary uplink continuously from before startup with Proton unavailable until protection returns. Repeat, beginning observation before interrupting Proton during an active transfer. In each outage, trigger and confirm a peer connection attempt, a tracker request, and a fresh, uncached torrent-related DNS lookup. Any direct torrent traffic on the ordinary uplink fails the check. Verify the transfer uses Proton after recovery. |

### SFTP checks for AC-FILE-01

**In CI**, evaluate the SSH configuration intended for the Pi with `sshd -T -C` for the dedicated file account, once with LAN connection parameters and once with Netcup connection parameters. Require `disableforwarding yes` in both results. With a disposable device key, copy a completed test file and verify that a write inside the completed directory is denied and the incomplete directory is inaccessible. Verify that an unauthenticated read of the completed file is denied. [OpenSSH effective configuration](https://man.openbsd.org/sshd#T)

**On the upgraded Pi**, confirm a uniquely named test file exists in `/srv/storage/seedbox/incomplete`. In the authenticated Mac and iPhone copy sessions, verify that only completed downloads are visible. Attempt to create a new disposable file inside the exported completed directory. Creation must fail. Verify that the incomplete directory cannot be listed and that its known test file cannot be read. Check that signed-out reads of the completed file are denied on both paths. From away, disconnect Netcup and attempt a fresh read of the same completed file over a new connection with a valid SFTP key. The read must fail.

## Tracker compatibility and the displayed ratio

For AC-ADD-01, identify the owner’s chosen tracker in the torrent’s tracker details and confirm a successful announce for this transfer. A fallback source can also complete the download. Transmission 4.1.4 reads v1 metadata in ordinary and hybrid torrents. Pure v2 torrent files remain a known compatibility gap. Record a tracker policy or format conflict against ADD-01 if it blocks a tracker the owner needs. [Per-tracker announce results](https://github.com/transmission/transmission/blob/4.1.4/docs/rpc-spec.md) · [4.1.4 torrent parser](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/torrent-metainfo.cc) · [Upstream v2 support discussion](https://github.com/transmission/transmission/issues/7592)

For one selected torrent with a nonzero selected download size, the 4.1.4 inspector and daemon calculate the native ratio as bytes uploaded divided by that size. During a partial download, this can differ from bytes uploaded divided by bytes downloaded so far. Compare the displayed ratio with the daemon’s at the displayed precision. A matching zero passes for the owner’s tracker sample. On that transfer or a separate one, have a controlled peer request enough pieces during a partial download to produce a visible nonzero ratio. Compare the inspector and daemon values then and again while seeding. [4.1.4 inspector](https://github.com/transmission/transmission/blob/4.1.4/web/src/inspector.js#L346-L364) · [4.1.4 daemon definition](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/transmission.h#L1569-L1574)

The earlier live acceptance records remain evidence for the then-deployed configuration. Verify the v1 naming implementation and its protected traffic on the Home Server after deployment. [Live acceptance](https://github.com/jrudavicius/home-server/issues/28)

## Planned v1 connectivity

The owner added incoming peer connections (`CONNECT-01`) and MaM support under `ADD-01` to v1 on December 11. Implement them as separate child issues of [#14](https://github.com/jrudavicius/home-server/issues/14), with separate PRs. Neither implementation depends on the other; final deployment and acceptance in [#28](https://github.com/jrudavicius/home-server/issues/28) require both. The existing Compose, host guard and deployment records do not establish either new capability.

### Incoming peer connections through Proton

Keep the existing host-managed `wg-proton` tunnel and protected `seedbox_vpn` bridge. Add supervised port allocation and renewal using Proton's supported NAT-PMP setup. Confirm that the account, P2P server and WireGuard profile permit forwarding when provisioning it. Treat the returned port and lease as runtime state; `TORRENT_CLIENT_PEER_PORT=51413` alone does not allocate an incoming port. [Proton manual port-forwarding guide](https://protonvpn.com/support/port-forwarding-manual-setup)

Coordinate the TCP/UDP mapping, the torrent client's listening port and a narrow host forwarding rule into its container. Permit new peer traffic only from `wg-proton` to that active destination and port. Do not publish the browser/RPC listener or forward peers from the home WAN or Netcup. Keep the existing guard, management routes and IPv6 restrictions. Disable competing client-side router port discovery and random port selection; reconcile the listening port after daemon restart so the static startup default cannot override the active allocation.

Reacquire and reconcile the allocation after tunnel reconnection or Seedbox restart, including changed addresses, ports and container destinations. Retire stale incoming rules when the lease or destination is no longer valid. A mapping failure must not weaken VPN-only egress. Give the owner redacted operational status for allocation, renewal and synchronization failures. Document provisioning and rollback with the implementation.

### MaM authorization through the torrent connection

The MaM staff reply supplied by the owner on December 11 approves Proton-assigned IP addresses and requires dynamic seedbox authorization for this separate-browser/home-server setup. Provider approval and incoming peer forwarding do not perform that authorization. MaM remains a required v1 acceptance tracker even when the owner browses from a different internet connection.

Run the updater through the same Proton exit as the torrent client, using Proton DNS and the same protection against direct fallback. Use a dedicated MaM session permitted to update the dynamic seedbox address. Keep its credentials outside Git, preserve refreshed session state with restricted permissions, and redact cookies and passkeys from diagnostics. Do not reuse the owner's ordinary browser session.

Before implementation, check MaM's current **Dynamic Seedbox API Walkthrough and Scripts** linked in the staff reply for the session restrictions, response format, cookie renewal and update limits. Those authenticated instructions were not available during this planning check. Record the verified contract in the child issue before marking it ready for implementation. Recover automatically from ordinary exit-address changes within that contract; honor rate limits and distinguish a retryable delay from a session that needs owner attention. An updater restart must preserve session state and the next permitted update time. This work does not add automated torrent discovery or submission.

### New acceptance evidence

| PRD scenario | Checks to add with implementation | Live evidence in #28 |
| --- | --- | --- |
| AC-CONNECT-01 | Exercise allocation, renewal, expiry/failure, changed ports, container restart and tunnel loss/recovery with controlled responses. In isolated network namespaces, allow the current peer destination through Proton and reject stale ports, other interfaces and browser/RPC ingress. Retain the VPN leak checks. | A controlled external peer initiates a connection through Proton and receives verified torrent data, initially and after Seedbox restart and VPN reconnection. Record the addresses and ports before and after; test a changed allocation. Recheck VPN protection with the new rules active. |
| AC-ADD-01-MAM | With a local API fixture, cover registration, unchanged address, changed address, refreshed cookie persistence, update throttling across restart, invalid session and network failure. Verify protected routing without using real account credentials in CI. | Browse MaM from a different connection while a MaM torrent announces successfully, downloads and seeds. Change the Seedbox's Proton exit in an agreed window, respect MaM's update limit, and confirm automatic authorization recovery and a subsequent successful announce. Record the observed update interval without secrets. |

Keep the earlier passed results as historical evidence. Leave these new checks open until they run against the reviewed deployment. Changing the shared Proton tunnel interrupts other services' outbound internet access, so arrange the live window separately; this planning change does not authorize or perform that interruption.
