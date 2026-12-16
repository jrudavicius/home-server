# Seedbox v1 Technical Design

The Seedbox PRD defines the v1 requirements. The dedicated `seedbox` stack and browser route are tracked in #77. The naming contract below is implemented by #81. The host peer service implements incoming connections for #85. The [MaM runbook](mam/README.md) covers authorization and recovery for #86. Live deployment and connectivity evidence belong in #28. [Seedbox PRD](prd.md) · [Implementation spec](https://github.com/jrudavicius/home-server/issues/14) · [Stack and route](https://github.com/jrudavicius/home-server/issues/77)

## Service directory and deployment

Use `services/seedbox/` for the Seedbox PRD, technical design, Compose and startup files, example configuration, and service-specific tests and fixtures. Its README links to the shared Komodo, Traefik, landing-page, host firewall, and CI configuration. [Seedbox directory guide](README.md)

Name the Komodo stack and Compose project `seedbox`. Give the coordinated deployment procedure a separate Seedbox action after the entrypoint has created the internal UI network. Plex belongs to the `media` stack. The owner can deploy or stop the Seedbox independently. Use **Seedbox** as the service name in owner-facing labels and instructions. Refer to its role as the **torrent client** throughout the Seedbox implementation and documentation. Name Transmission when identifying the selected product or details specific to it, such as its image, version, product-specific settings, and integration behavior. [Komodo stacks](../../komodo/stacks.toml) · [Deployment procedure](../../komodo/procedures.toml)

The torrent client has one writable profile owner. Provision its v1 profile, credentials, networks, and downloaded-content paths before deployment. Plex remains available independently through `media`. [Pi deployment and acceptance](https://github.com/jrudavicius/home-server/issues/28)

## V1 naming

Use the following role-based names in code, configuration, tests and operational documentation. No aliases, data migration, or compatibility with pre-v1 deployment names are required. Preserve the literal names required by the selected software, including its image, binaries, RPC headers and internal routes.

| Purpose | V1 name or default |
| --- | --- |
| Owner username, supplied as a Komodo Core secret | `TORRENT_CLIENT_USERNAME` |
| Proton DNS server | `TORRENT_CLIENT_DNS` |
| Incoming peer port | Runtime TCP/UDP allocation managed by `seedbox-peer.service` |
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

The **Seedbox** card on `https://homewherever.duckdns.org/` opens `https://seedbox.homewherever.duckdns.org/`. Private DNS supplies the Pi’s local address at home and `10.77.77.2` over Netcup. Use the same URLs on both networks. [Private HTTPS deployment](../../stacks/entrypoint/README.md) Each device has its own WireGuard key and tunnel IPv4 address. [Private access on the Pi](../../host/portable/README.md#access-and-operation)

- On the Netcup gateway, register the iPhone’s public key with its assigned `/32` in that peer’s `AllowedIPs`. Allow forwarding from the iPhone to the Pi and established replies.
- On the Pi, append the iPhone’s `/32` to the Netcup peer’s `AllowedIPs` alongside the gateway and Mac entries. WireGuard then accepts packets from the iPhone through that peer, and NetworkManager’s `peer-routes=true` installs the return route. Add the iPhone’s address to the Pi’s management allowlist. [WireGuard peer routing](https://www.wireguard.com/#cryptokey-routing)
- On the iPhone, include the Pi’s `10.77.77.2/32` in the Netcup peer’s `AllowedIPs` so browser traffic to the Pi uses the tunnel.

Traefik redirects the dedicated Seedbox root to `/web/`. The stock interface, assets, `/rpc` and authenticated status at `/mam/` share that origin on private TCP 443. Mousehole uses `https://mousehole.homewherever.duckdns.org/web/` and a separate dashboard password. Traefik reaches the torrent client’s guarded RPC gateway on the internal UI bridge. The daemon binds its raw RPC listener to container loopback. The host does not publish that port. The proxy prefixes the allowed UI and RPC paths with `/transmission` internally. Reject the old HTTP `/seedbox/` routes. Continue to reject the default and configured blocked hostnames and the old direct browser and RPC paths. [Current proxy routes](../../stacks/entrypoint/traefik/dynamic.yml)

The torrent client authenticates the owner with its configured username and mounted password secret. Torrent egress uses the `seedbox_vpn` bridge, the Pi’s Proton tunnel, and Proton DNS. The host firewall blocks direct internet fallback, IPv6 is disabled for the torrent client, and the UI bridge has no internet gateway. [Seedbox Compose](docker-compose.yml) · [Host VPN guard](../../host/portable/README.md)

## Download directories and continued seeding

The Home Server’s data HDD is mounted at `STORAGE_PATH`, which defaults to `/srv/storage`. The Seedbox uses `SEEDBOX_PATH=${STORAGE_PATH}/seedbox`, giving it `/srv/storage/seedbox` on the Pi. The torrent client mounts that directory at `/downloads` and its `watch` subdirectory at `/watch`. [Compose mounts](docker-compose.yml)

| Use | Path in torrent client | Default path on the Pi |
| --- | --- | --- |
| Partial downloads | `/downloads/incomplete` | `/srv/storage/seedbox/incomplete` |
| Completed downloads and seeding | `/downloads/complete` | `/srv/storage/seedbox/complete` |
| Watched torrent files | `/watch` | `/srv/storage/seedbox/watch` |

The startup script creates missing download directories for the daemon’s UID and GID (both `1000`). Existing directories must already allow that identity to write. Each start sets the session’s incomplete and completed paths and disables the ratio and idle-time stopping limits. New torrents inherit both limits. The torrent client moves finished content to the completed directory and seeds the original there. [Transmission file locations and seeding settings](https://github.com/transmission/transmission/blob/4.1.4/docs/Editing-Configuration-Files.md)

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

CI checks the protected bridge, UI isolation, Proton DNS, disabled IPv6 and the private landing-page listener. The private-access smoke test exercises the public webhook boundary. The Seedbox smoke uses the selected daemon image, disposable credentials, and a generated torrent file. The connectivity section covers automated peer tests and the live checks on the upgraded Home Server. [CI workflow](../../.github/workflows/validate.yml) · [Compose network checks](tests/test_seedbox_network.py) · [PRD acceptance scenarios](prd.md#success-and-acceptance-criteria)

| PRD scenario | CI checks for issue #14 | Acceptance on the upgraded Home Server |
| --- | --- | --- |
| AC-ACCESS-01 | Follow the Seedbox card through Traefik. Verify the stock UI loads its assets, signs in, refreshes the list, and sends RPC requests to `/rpc` on the dedicated Seedbox HTTPS host. Deny an anonymous list request, verify that the torrent client has no host-published port, and check the blocked hostnames and direct paths. | On the Mac and iPhone, follow the card at home with Netcup disconnected. Check the URL, sign in, and refresh the list. Repeat from away over Netcup. Disconnect while signed in and verify that both the sign-in page and a fresh list request are unreachable. Record the results in #28. |
| AC-ADD-01 | Submit the generated `.torrent` to the isolated daemon and verify it appears in the list. | Upload a seeded torrent file from the owner’s chosen tracker and confirm that tracker accepts an announce. In the default per-torrent view, read size, native torrent ratio, status, and other available details. Observe the transition from downloading to seeding and compare the ratio with the daemon in both phases as described below. |
| AC-SEED-01 | Verify that a new torrent inherits disabled ratio and idle-time stopping limits, moves finished content to the completed directory, and keeps seeding. | Add a torrent with normal defaults and verify that neither stopping limit applies. Once complete, confirm the downloaded content remains in the completed directory and the torrent keeps seeding. Stop the torrent manually and confirm seeding stops. |
| AC-PRIV-01 | Keep the Compose network checks and run the [existing isolated firewall test](../../host/portable/test_network.py) in its temporary Linux network namespaces. | During a protected transfer, verify peer, tracker, and torrent DNS traffic on Proton. Observe the ordinary uplink continuously from before startup with Proton unavailable until protection returns. Repeat, beginning observation before interrupting Proton during an active transfer. In each outage, trigger and confirm a peer connection attempt, a tracker request, and a fresh, uncached torrent-related DNS lookup. Any direct torrent traffic on the ordinary uplink fails the check. Verify the transfer uses Proton after recovery. |

## Tracker compatibility and the displayed ratio

For AC-ADD-01, identify the owner’s chosen tracker in the torrent’s tracker details and confirm a successful announce for this transfer. A fallback source can also complete the download. Transmission 4.1.4 reads v1 metadata in ordinary and hybrid torrents. Pure v2 torrent files remain a known compatibility gap. Record a tracker policy or format conflict against ADD-01 if it blocks a tracker the owner needs. [Per-tracker announce results](https://github.com/transmission/transmission/blob/4.1.4/docs/rpc-spec.md) · [4.1.4 torrent parser](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/torrent-metainfo.cc) · [Upstream v2 support discussion](https://github.com/transmission/transmission/issues/7592)

For one selected torrent with a nonzero selected download size, the 4.1.4 inspector and daemon calculate the native ratio as bytes uploaded divided by that size. During a partial download, this can differ from bytes uploaded divided by bytes downloaded so far. Compare the displayed ratio with the daemon’s at the displayed precision. A matching zero passes for the owner’s tracker sample. On that transfer or a separate one, have a controlled peer request enough pieces during a partial download to produce a visible nonzero ratio. Compare the inspector and daemon values then and again while seeding. [4.1.4 inspector](https://github.com/transmission/transmission/blob/4.1.4/web/src/inspector.js#L346-L364) · [4.1.4 daemon definition](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/transmission.h#L1569-L1574)

The earlier live acceptance records remain evidence for the then-deployed configuration. Verify the v1 naming implementation and its protected traffic on the Home Server after deployment. [Live acceptance](https://github.com/jrudavicius/home-server/issues/28)

## V1 connectivity

Incoming peer connections (`CONNECT-01`) and MaM support under `ADD-01` have independent implementation issues. Final deployment and acceptance require both. [Seedbox v1](https://github.com/jrudavicius/home-server/issues/14) · [Deployment and acceptance](https://github.com/jrudavicius/home-server/issues/28)

### Incoming peer connections through Proton

`seedbox-peer.service` runs on the Pi. Its Python helper binds a UDP socket to both `wg-proton` and its IPv4 address and requests Proton's 60-second mapping from `10.2.0.1:5351` for UDP and TCP. It validates both NAT-PMP responses and requires a common unprivileged port distinct from RPC port 9091. The earlier expiry bounds the lease, measured from the first request. [Host helper](../../host/portable/seedbox_peer.py) · [Proton manual setup](https://protonvpn.com/support/port-forwarding-manual-setup) · [NAT-PMP wire format](https://www.rfc-editor.org/rfc/rfc6886#section-3.3)

Renewal is due by the midpoint of the shorter grant. The helper reserves 32 seconds for client synchronization, gateway replies and firewall operations when the grant allows it. A 60-second grant is due for renewal after 28 seconds and a 40-second grant after 8. For grants too short to reserve that time, the helper uses the earlier of the next five-second poll and the midpoint. It checks an active port before requesting its next grant. If checking a newly assigned port takes it into the renewal window, the helper refreshes the grant once and verifies any changed port before installing the rule.

Every five seconds the helper checks the tunnel, the container ID and start time, and the container's address on the standard `seedbox_vpn` Docker bridge. It executes the RPC helper in that container by ID. The helper uses the mounted credentials over loopback and reads back the peer settings. It verifies that the Transmission daemon owns the eligible IPv4 TCP and UDP sockets by matching their inodes to its file descriptors. After a bind conflict clears, it retries a missing listener by changing the port away and back on the running daemon. Startup disables router discovery and random port selection and preserves the profile's peer port. The host checks both endpoints again before publishing ingress. A pending request marker ties the allocation and any immediate renewal to the same guard table. Publication consumes that marker in the same nftables transaction as the forwarding rules. A guard refresh discards the marker, so the helper must obtain a fresh grant even if the tunnel identity is unchanged. A replaced endpoint also triggers fresh allocation. A daemon restart within the same container triggers another settings check. [RPC helper](sync-peer-port.py) · [Startup](start.sh)

The guard reserves conntrack bit `0x40000000` for this DNAT. An atomic nftables transaction installs the Proton interface index and address, bridge index, container address, and a kernel-timed port. DNAT runs before Docker's destination NAT. The forward chain rechecks the original tunnel address, interfaces, translated endpoint, direction and live port on every marked packet, then drops unmatched marked flows before its general established-flow rules. This cuts off a busy peer whose cached NAT destination belongs to the old container. A new peer can connect immediately. Docker's iptables backend receives one `DOCKER-USER` exception for original, marked DNAT entering from Proton towards a Docker bridge. The input hook drops new TCP/UDP arriving from Proton for host listeners. [Host guard](../../host/portable/network.py) · [Stateful NAT](https://wiki.nftables.org/wiki-nftables/index.php/Performing_Network_Address_Translation_%28NAT%29) · [Docker filter order](https://docs.docker.com/engine/network/firewall-iptables/)

On allocation, renewal or synchronization failure the service clears ingress and retries. The kernel deadline also applies if the helper stalls. On stop, systemd clears the peer rules and removes the service's Docker exception. The egress guard continues to protect outgoing connections. [Provisioning, rollback and live checks](README.md#proton-peer-forwarding)

### MaM authorization through the torrent connection

The MaM staff reply supplied by the owner on December 11 approves Proton-assigned IP addresses and requires dynamic seedbox authorization for this separate-browser/home-server setup. Provider approval and incoming peer forwarding do not perform that authorization. MaM remains a required v1 acceptance tracker even when the owner browses from a different internet connection.

The owner confirmed this design on December 11 after reviewing exported MaM documentation and forum pages. [Implementation contract and source record](https://github.com/jrudavicius/home-server/issues/86)

#### Updater, session and private access

Use Mousehole v0.6.0 as a separate supervised container in the Seedbox stack, pinned to a version and image digest supporting `linux/arm64`. Traefik reaches Mousehole over the existing internal `seedbox_ui` bridge. Give `seedbox_vpn` the higher `gw_priority` so it supplies Mousehole's default route, as it does for the torrent client. Use Proton DNS, disable IPv6 and keep the host guard active so MaM requests use the torrent client's actual Proton exit. The host owns `wg-proton`; this does not introduce Gluetun or share the torrent client's network namespace. The Home Server is the account's only automatic Dynamic Seedbox IP updater. [Proxy networks](../../stacks/entrypoint/docker-compose.yml) · [Torrent client networks](docker-compose.yml) · [Mousehole release](https://github.com/t-mart/mousehole/releases/tag/v0.6.0)

The owner creates a dedicated API session using the updater's VPN exit address, selects **ASN** locking and enables **Allow Session to set Dynamic Seedbox**. Automatic recovery covers addresses within the configured ASNs. A previously unconfigured ASN or an invalid/revoked cookie needs owner repair; provider approval alone does not add ASNs to the session. Do not reuse a browser or another application's session. [Session setup](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/getting-your-cookie.md) · [Session errors and repair](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/mam-errors.md)

Keep the initial cookie and Mousehole authentication credentials in restricted files outside Git. Use the supported `_FILE` inputs and persist `/var/lib/mousehole`, which contains the refreshed cookie in plaintext. Seed-cookie input only initializes absent state; changing that input later does not replace an existing cookie. Document owner replacement through the authenticated private UI and persist rotations supplied by MaM. Protect state files and their backups, and redact cookies, tracker passkeys and full announce URLs from diagnostics. [Configuration](https://github.com/t-mart/mousehole/blob/v0.6.0/README.md)

Provide authenticated Mousehole browser access through the existing private management boundary, reachable at home and over Netcup. Keep the UI, API, health and metrics off public ingress and configure explicit Host/Origin allowlists. This scope adds no new external notification channel or Prometheus deployment. [Security guide](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/security-guide.md)

Add a **MaM authorization** link to the Seedbox entry on the private landing page. It opens an authenticated, read-only view of the same cached verdict the coordinator uses for recovery, with the contact age and the next action. Mousehole v0.6.0 colors an HTTP 200 green even when the update's success flag is false. For that response, show **Authorization unconfirmed**, direct the owner to check the last response and next scheduled contact, and withhold the reannounce. Use the same verdict in redacted logs. Link to Mousehole's own dashboard as **Manage Mousehole cookie** for session repair. [Mousehole status classifier](https://github.com/t-mart/mousehole/blob/v0.6.0/src/shared/public-state.ts#L60-L73) · [Dashboard indicator](https://github.com/t-mart/mousehole/blob/v0.6.0/src/frontend/components/mam-response.tsx#L259-L289) · [API state](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/API.md)

#### Request contract and recovery timing

The owner's endpoint PDF documents `GET https://t.myanonamouse.net/json/dynamicSeedbox.php`, authenticated by the dedicated `mam_id` cookie, with no request payload. MaM derives the address from the request source. Interpret the HTTP status together with the JSON `Success` value: accepted `Completed`/`No change`, throttled `429 Last change too recent`, rejected `403` session/permission errors, or a transport/unexpected-response failure. Preserve a replacement cookie from `Set-Cookie`. The implementation contract in #86 contains the source attribution and response cases.

Keep Mousehole's `MOUSEHOLE_UPDATE_INTERVAL_SECONDS=300` and default ten-second request timeout. It contacts MaM on startup and schedules the next automatic contact approximately 300 seconds after each attempt completes, including a 429 or network failure. The endpoint PDF states a rolling one-hour limit; Mousehole's author describes that as an account-wide limit between IP changes, and the supplied forum page 13 explicitly explains hourly IP-changing freedom and intentional contacts on every interval. That maintainer interpretation, consistent with the documented `No change` response, is the agreed basis for normal Mousehole retries; it is not a new staff ruling. [Author's error guidance](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/mam-errors.md#429-last-change-too-recent) · [v0.5 behavior change](https://github.com/t-mart/mousehole/blob/v0.6.0/CHANGELOG.md#v050---2026-06-20) · [Scheduler](https://github.com/t-mart/mousehole/blob/v0.6.0/src/backend/contact.ts)

MaM owns the authoritative cooldown. Persist Mousehole's cookie and recorded results, but do not add a custom local cooldown, cron job or VPN reconnect hook. An updater restart can contact MaM immediately; it neither resets nor bypasses the server limit. With a stable eligible exit, valid session and reachable API, the next attempt follows the normal approximately five-minute cycle. A recent accepted IP change can add the remaining hourly cooldown. Further IP changes, outages and required session repair prevent a universal maximum recovery deadline. Record authorization recovery separately from the next successful tracker announce.

#### Reannounce after authorization recovers

The local coordinator reads Mousehole's authenticated, cached `GET /state`. Accept authorization only on a fresh contact with `reached=true`, an `ipUpdate` with HTTP 200 and `success=true`, and a recorded exit address. Persist pending work when authorization recovers or the accepted exit changes. Repeated successful contacts at the same exit do not create more work.

Mousehole keeps the latest contact and records IP or ASN changes in its history. A rejection and recovery on the same address can both occur while the coordinator is offline. On restart, wait for a new accepted contact, even on the previous exit. Compare each eligible torrent's latest completed tracker announce with its last durably reconciled result and time. Queue each failure recorded during the gap that is still outstanding, using the torrent hash and failed announce time to deduplicate it. A later successful announce satisfies the pending item. A restart with uninterrupted success creates none. Leave the retry to Transmission if the daemon has lost the result or its ordering is unclear. [Mousehole contact history](https://github.com/t-mart/mousehole/blob/v0.6.0/src/backend/contact.ts#L43-L75) · [Transmission tracker statistics](https://github.com/transmission/transmission/blob/4.1.4/docs/rpc-spec.md#L406-L435)

Use Transmission 4.1.4's native `torrent_reannounce` operation, with explicit stable torrent hashes, only for currently running torrents whose complete tracker list is MaM-only and has a single tier. Match validated tracker hostnames rather than torrent names, labels or substring matches; never log passkey-bearing URLs. Unknown, mixed-tracker, multi-tier, stopped and queued torrents retain native retry behavior. The RPC applies to the whole torrent and its native check permits an announce when any tier allows it; restricting the helper to one tier avoids advancing another tier's cooldown. Never issue an empty or omitted torrent selection. Do not start/stop torrents, alter tracker lists or reset timers. [RPC specification](https://github.com/transmission/transmission/blob/4.1.4/docs/rpc-spec.md) · [RPC running/eligibility check](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/rpcimpl.cc#L420-L435) · [All-tier behavior](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/announcer.cc#L967-L976)

A torrent keeps its hash when the owner edits its trackers. Serialize tracker-changing operations and the helper's final check and dispatch, for example at a private RPC gateway shared by the stock UI, other writers and the coordinator. Include edits and operations that can replace the torrent under the same hash. Hold the lock from the final read of running state and the complete tracker list until the daemon processes the reannounce RPC. An edit that finishes first is visible to the check. An edit arriving during dispatch waits its turn. If any writer can bypass that ordering, leave the affected torrent on native retries. Ordinary owner edits remain available.

After a tracker error, Transmission can schedule the next announce using the tracker's `interval` while opening its manual-announce gate at a shorter `min interval`. The RPC exposes the next announce time without identifying the source of the delay. Leave the scheduled retry to Transmission whenever a tracker-requested wait could still apply. An earlier request is eligible for a known client-only delay, such as a transport timeout with no tracker reply, once the daemon permits a manual announce. Recheck the latest tracker result before dispatch. [Failure scheduling](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/announcer.cc#L905-L920) · [Tracker intervals and manual timing](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/announcer.cc#L1025-L1070)

Use the daemon's manual-announce gate and avoid the deprecated `manual_announce_time` field. If the daemon defers a permitted request or RPC is unavailable, keep bounded pending work and revalidate authorization, tracker timing and torrent eligibility before retrying. Reconcile announce timestamps across restarts and observe the subsequent tracker result to determine whether a request was sent and accepted. [Native retry delays](https://github.com/transmission/transmission/blob/4.1.4/libtransmission/announcer.cc#L257-L282)

Authorization failures, throttling or coordinator failures must never restart the shared Proton tunnel or pause all torrents. Keep operational status actionable and distinct from process liveness. Automatic torrent discovery/submission and account-page automation remain outside this issue. Agents must not browse or call MaM pages/endpoints; use the owner's supplied documents and local fixtures. The owner performs account setup and MaM-side live checks in #28.

### New acceptance evidence

| PRD scenario | Automated checks | Live evidence in #28 |
| --- | --- | --- |
| AC-CONNECT-01 | Exercise allocation, renewal, expiry/failure, changed ports, container restart and tunnel loss/recovery with controlled responses. In isolated network namespaces, keep an established UDP peer sending across container replacement on the same allocated port. Verify delivery to the retired destination stops at cutover, a new peer reaches the replacement, and an unrelated established flow continues. Check stale ports, other interfaces, browser/RPC isolation and VPN leaks. | A controlled external peer initiates a connection through Proton and receives verified torrent data, initially and after Seedbox restart and VPN reconnection. Record the addresses and ports before and after; test a changed allocation. Recheck VPN protection with the new rules active. |
| AC-ADD-01-MAM | Use local fixtures for accepted/no-change contacts, changed exits, cookie rotation/restart, server-owned cooldown across restart, rejection, timeout and stale state. Exercise protected routing, private UI access, the [MaM implementation fixtures](#mam-implementation-fixtures), and the pinned daemon with explicit torrent selection, native timing and paused/queued/mixed/multi-tier controls. CI makes no real MaM requests. | The owner browses MaM from another connection while a MaM torrent announces successfully, downloads and seeds. In an agreed shared-tunnel window, change to an exit within an allowed ASN. Record contact timing, any cooldown, accepted authorization, the permitted recovery reannounce and a successful tracker result separately. Verify refreshed state survives restart, owner-repair status is actionable and unrelated/paused torrents are unchanged. The owner checks MaM's Client Status page. |

Keep the earlier passed results as historical evidence. Leave these new checks open until they run against the reviewed deployment. Changing the shared Proton tunnel interrupts other services' outbound internet access, so arrange the live window separately; this planning change does not authorize or perform that interruption.

#### MaM implementation fixtures

- Stop the coordinator after accepted authorization on address A. While it is offline, record a rejection, a failed tracker announce, then accepted authorization on A. After a fresh accepted contact, verify the failure is reconciled once. When an early retry is permitted, observe one recovery reannounce at the tracker. A second restart must not replay it. Repeat with uninterrupted success, and with a newer successful tracker announce during the gap. Both controls must issue zero recovery requests.
- Have the local tracker return a failed announce with an `interval` longer than its `min interval`. Restore authorization before the longer interval expires. Verify that the helper leaves the retry to Transmission and the tracker records no announce during the wait, including after the manual gate opens. In a separate case with a confirmed client-only timeout, observe the permitted recovery request once the native gate opens.
- Feed the updater an upstream HTTP 200 with `Success=false`. Follow **MaM authorization** from the private landing page in an authenticated browser. Assert that the page shows **Authorization unconfirmed**, contact age and the next action, with no accepted indicator or recovery reannounce. A fresh, accepted HTTP 200 with `Success=true` on a known exit must display accepted authorization.
- Select a running, single-tier MaM-only torrent, then apply a stock-UI tracker edit that adds a second tier before the final dispatch. Verify the edit succeeds, the helper skips the RPC, and the added tier receives no helper-triggered announce. Also verify that an edit arriving during the guarded dispatch waits for the daemon to process it, and that an uncoordinated writer causes the helper to use native retries.
- Verify that the authenticated private route reaches Mousehole through Traefik on `seedbox_ui` and that the running updater's default route uses `seedbox_vpn`. With Proton unavailable at startup and lost during operation, check that updater HTTP and DNS stay off the ordinary uplink. The public listener must deny the UI, API, health and metrics routes.
