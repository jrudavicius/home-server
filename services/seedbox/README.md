# Seedbox

Open **Seedbox** on the private Home Server landing page. The card opens `https://seedbox.homewherever.duckdns.org/`. [Provision trusted HTTPS and private DNS](../../stacks/entrypoint/README.md) before the cutover. Sign in to the torrent client to add a torrent file or inspect a transfer. Completed downloads stay on the Home Server and keep seeding until the owner stops them. [Product requirements](prd.md) · [V1 technical design](v1-technical-design.md)

| Task | Files |
| --- | --- |
| Provision MaM authorization, repair the session or roll back | [MaM owner runbook and live acceptance for #28](mam/README.md) |
| Deploy the `seedbox` project | [Compose](docker-compose.yml), [example environment](.env.example), [torrent client startup](start.sh) |
| Verify the service | [Fresh browser access and seeding](tests/smoke_seedbox_access.py), [Compose network checks](tests/test_seedbox_network.py), [disposable fixtures and seeding check](tests/fixtures/) |
| Deploy through Komodo | [Stack definitions](../../komodo/stacks.toml), [deployment procedure](../../komodo/procedures.toml), [mounts and Proton DNS](../../komodo/variables.toml) |
| Trace browser and torrent traffic | [Landing page](../../stacks/entrypoint/entrypoint/index.html.template), [Traefik routes](../../stacks/entrypoint/traefik/dynamic.yml), [host firewall](../../host/portable/network.py), [network setup](../../host/portable/README.md) |
| Run CI | [Workflow](../../.github/workflows/validate.yml), [local checks](../../docs/operations.md#ci-and-local-verification) |

## Provision and deploy v1

For a first v1 installation, provision the settings below. Keep the password file separate from the writable client profile. For an existing v1 installation, follow the peer forwarding upgrade instructions below. [Naming contract](v1-technical-design.md#v1-naming)

| Setting | Default or source |
| --- | --- |
| `TORRENT_CLIENT_USERNAME` | Owner username in the private root `bootstrap.env`; rendered as a Komodo Core secret |
| `TORRENT_CLIENT_CONFIG_PATH` | Empty initial profile directory at `/srv/server/config/torrent-client` |
| `TORRENT_CLIENT_USER_PASSWORD_FILE` | Restricted password file at `/srv/server/secrets/torrent-client/torrent_client_user_password.txt` |
| `TORRENT_CLIENT_DNS` | Proton tunnel resolver, default `10.2.0.1` |
| Peer port | Assigned at runtime by Proton |
| `ENTRYPOINT_BLOCKED_HOST` | Additional private-proxy hostname to reject, default `transmission.home.arpa`; the default hostname is always rejected |
| `SEEDBOX_PATH` | Data HDD directory, default `/srv/storage/seedbox` |

1. Arrange the deployment window in [#28](https://github.com/jrudavicius/home-server/issues/28). A push to `main` can trigger `home-server-deploy`, so keep that trigger paused until the v1 configuration is provisioned. Finish any active deployment before preparing the reviewed revision. Merge and live deployment require the owner's explicit instruction.
2. Prepare and verify the [data HDD and download directories](v1-technical-design.md#prepare-the-seedbox-directories), the empty profile directory, and the password file. Set `TORRENT_CLIENT_USERNAME` in `/srv/komodo/bootstrap.env`. Keep the password file outside both the checkout and profile, readable by the deployment account, container root and the recovery worker's UID/GID 1000 through its restricted file mount. Compose mounts it read-only at `/run/secrets/torrent_client_user_password`.
3. Install and verify the [host Proton guard](../../host/portable/README.md), including denial before the Proton route exists and after it is lost. Provision the external `seedbox_vpn` bridge with IPv6 disabled. Before starting the torrent client, verify Proton forwarding support and install the allocator helper and systemd unit on the Pi using steps 1–3 of the [peer forwarding runbook](#proton-peer-forwarding).
4. Provision the [private HTTPS entrypoint](../../stacks/entrypoint/README.md) and its certificate storage. Complete the [MaM provisioning steps](mam/README.md#provision-in-the-28-window), including sole-updater confirmation, private DNS, credentials and persistent state. Deploy `entrypoint` first to create the internal, IPv6-disabled `seedbox_ui` bridge, then deploy `seedbox`. Choose the path for this installation.

   - **Komodo.** From the reviewed root configuration, render the new Core secret. Sync `home-server-resources` and verify the Seedbox paths, DNS, username reference, and entrypoint's blocked hostname. The coordinated procedure orders both stacks. [Root bootstrap command](../../README.md#credential-setup)
   - **Manual Compose.** Populate private `.env` files from the entrypoint and Seedbox examples. Follow the [entrypoint preflight and deployment](../../stacks/entrypoint/README.md#deploy-both-projects), then run `docker compose up -d` from `services/seedbox/`.

5. After either deployment, enable and start the allocator on the Pi with `sudo systemctl enable --now seedbox-peer.service`. Verify that the client port matches the timed firewall rule and observe a successful renewal. [Check the lease and listener](#check-the-lease-and-listener)
6. Confirm `seedbox-torrent-client` is the only running owner of its profile, has no published host port, uses `seedbox_vpn` for protected egress and `seedbox_ui` for the private proxy, and receives Proton DNS with IPv6 disabled. Complete the [live checks for #28](#live-checks-for-28) before resuming the deployment trigger.

## Proton peer forwarding

Provision the host service from the reviewed checkout during the #28 window. Record the deployed revision and preserve the previous guard helper, Proton profile, endpoint configuration and Seedbox stack revision in private storage. An upgrade uses the existing profile, password file and downloaded content.

1. In the Proton account, verify a paid plan with forwarding, select a P2P server (⇄), and confirm the WireGuard profile was generated with **NAT-PMP (port forwarding)** enabled and Moderate NAT off. Check the actual server endpoint with `sudo wg show wg-proton endpoints`. If a profile change is needed, stage the new IPv4 settings privately and match its endpoint/port in `/etc/home-server/portable-network.json`. Preserve the existing NetworkManager interface name, full-tunnel routing, mark and DNS policy. Activating a different profile interrupts outbound internet access for **all** shared Proton users. Schedule that switch with private Netcup access and a timed restoration available. [Proton manual setup](https://protonvpn.com/support/port-forwarding-manual-setup) · [Host routing and guard](../../host/portable/README.md)
2. Verify `ip -4 route get 10.2.0.1` selects `wg-proton`. Inspect `docker network inspect seedbox_vpn` locally for the non-internal bridge with IPv6 disabled. Its kernel name must match the host guard's `br-*` interfaces. Check `sudo iptables -C FORWARD -j DOCKER-USER` for Docker's iptables backend, and reserve conntrack mark bit `0x40000000` for the peer service. Keep the home router and Netcup free of peer forwards.
3. Run `sudo python3 host/portable/test_network.py` from the reviewed checkout. Install the guard update and the systemd service on the Pi. Reloading the active guard atomically refreshes its rules and endpoint routes.

   ```sh
   sudo install -m 0755 host/portable/network.py /usr/local/sbin/home-server-network
   sudo install -m 0755 host/portable/seedbox_peer.py /usr/local/sbin/seedbox-peer
   sudo install -m 0644 host/portable/seedbox-peer.service /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl reload home-server-network.service
   ```

4. Before upgrading an existing deployment, complete [MaM provisioning](mam/README.md#provision-in-the-28-window), including worker access to the owner password file, and deploy the reviewed `entrypoint` stack. Deploy the reviewed `seedbox` stack with its read-only scripts. This recreates the torrent client and briefly interrupts transfers and its private browser. Start the allocator with `sudo systemctl enable --now seedbox-peer.service`. It uses the client's mounted credentials inside the container. Proton account credentials and WireGuard keys stay in the existing private provisioning path.

### Check the lease and listener

```sh
sudo systemctl is-active home-server-network.service seedbox-peer.service
sudo journalctl -u seedbox-peer.service -n 12 --no-pager
sudo nft list set inet home_server_portable seedbox_port
sudo nft list chain inet home_server_portable seedbox_dnat
sudo nft list chain inet home_server_portable seedbox_forward
docker inspect -f '{{with index .NetworkSettings.Networks "seedbox_vpn"}}{{.IPAddress}}{{end}}' seedbox-torrent-client
docker exec seedbox-torrent-client sh -ec '
  export TR_AUTH="$USER:$(cat "$FILE__PASS")"
  transmission-remote 127.0.0.1:9091 --authenv --json --session-info |
    jq ".result | {peer_port, peer_port_random_on_start, port_forwarding_enabled}"
'
```

Match the logged port, timed set, DNAT destination and RPC port. Both Boolean settings should be false. Observe a second successful lease and a refreshed timeout. An endpoint failure calls for checking the interface, bridge and running container. Allocation or renewal failures call for checking the profile, server and route to the gateway. For synchronization failures, check daemon readiness, mounted credentials and peer socket availability. A failure closes ingress while the service retries and the guard protects egress.

### Roll back peer forwarding

Stop renewal with `sudo systemctl disable --now seedbox-peer.service`. Check that the port set and both peer chains are empty and the `home-server-seedbox-peer` exception is absent from `sudo iptables -S DOCKER-USER`. Keep the updated guard active. It drops marked flows that previously reached a container, including a UDP peer that keeps sending.

To restore the previous stack, deploy the saved revision with its original mounts. To also restore the previous guard, wait out the provider lease, then list tagged flows with `sudo conntrack -L --mark 0x40000000/0x40000000` (Debian package `conntrack`). While the updated guard still blocks them, delete any matches with `sudo conntrack -D --mark 0x40000000/0x40000000` and verify the list is empty. Restore the matched guard helper and reload its unit. Remove the disabled peer unit and helper and run `sudo systemctl daemon-reload`. If the Proton profile changed, restore it with the matching endpoint configuration in the agreed shared-tunnel window. Verify private access, protected egress and direct-fallback denial.

## Deployment impact

This version requires the new bootstrap username key, Komodo settings, profile and password paths, and network names before deployment. Missing required settings fail configuration; an empty username or password also prevents daemon startup. The initial profile starts with an empty torrent list; this implementation does not transfer pre-v1 state.

Root bootstrap changes reload Core secrets. Entrypoint and the torrent client are recreated for the network changes, interrupting their private browser access and torrent transfers during deployment. The shared Komodo TOML also triggers change detection for entrypoint, observability and media, so schedule a coordinated service window even though Plex remains independently deployable. The completed-content path and host VPN policy stay the same.

Historical acceptance records describe the configuration tested at the time. CI cannot establish live device reachability or Proton protection. After deployment, record the browser, seeding and Proton results in #28.

## Live checks for #28

1. With the lease, listener and rules verified above, obtain the Proton **public exit IPv4** from the Pi with `curl -4 --interface wg-proton --fail https://ip.me`. Prepare a seeding test torrent with known content and record its info hash and file checksum. Give a controlled external peer the torrent metadata. Use an empty download directory and disable alternate peers and web seeds for this test.
2. Start a capture on the Pi with `sudo tcpdump -ni wg-proton -Q in "tcp dst port $port and tcp[tcpflags] & (tcp-syn|tcp-ack) = tcp-syn"`, setting `port` to the current allocation. From a separate internet connection have the receiving peer explicitly add the public exit IPv4 and port and initiate a fresh TCP connection. Confirm the inbound SYN, the incoming peer in Transmission, and verified torrent data at the receiver. Record the revision, time, allocation, direction and matching checksum.
3. Restart the Seedbox. Wait for automatic synchronization and repeat the external dial and verified download with fresh receiver state. In the authorized shared-tunnel window, reconnect Proton and repeat, covering a changed VPN address or assigned port. Record the before/after tunnel and container addresses, ports, old rule removal, renewal and incoming connection evidence privately or redacted in [#28](https://github.com/jrudavicius/home-server/issues/28).
4. Repeat PRIV-01 with the new rules active. Capture the ordinary uplink continuously from before startup with Proton unavailable through recovery, then in a separate run from before interrupting an active transfer through recovery. During **each** outage trigger and confirm peer, tracker and uncached torrent DNS attempts. Require zero direct torrent traffic on the uplink, observe all three traffic classes on Proton when healthy, and confirm the transfer resumes. Probe the peer port on the Pi's LAN and Netcup addresses, direct TCP 9091, and public browser/RPC routes. All must deny access. Verify the authenticated private route below. [PRD privacy and connectivity scenarios](prd.md#success-and-acceptance-criteria)

- On the Mac and iPhone at home, disconnect Netcup, open `https://homewherever.duckdns.org/` and follow **Seedbox**. In a fresh browser session, verify the sign-in challenge, refresh the list, upload a torrent and open its inspector. Verify a trusted HTTPS connection and keep the UI, asset and RPC requests on `seedbox.homewherever.duckdns.org`. Check the status link and the separate Mousehole login.
- Repeat on both devices from away over Netcup using the same HTTPS addresses. Disconnect Netcup while signed in. Verify the sign-in page is unreachable and a fresh torrent-list POST fails. Use a new request to distinguish loss of access from data already visible in a tab.
- Test both `transmission.home.arpa` and `ENTRYPOINT_BLOCKED_HOST`, port `9091`, `/transmission/web/` and `/transmission/rpc` at home and over Netcup. With a valid owner login, also try `/seedbox/web/` and `/seedbox/rpc` on both blocked hostnames. All restricted routes must refuse access without redirecting. Verify the other landing-page services and the existing public webhook boundary. Record device results, seeding checks and live traffic observations in [#28](https://github.com/jrudavicius/home-server/issues/28). [Full seeding and VPN acceptance scenarios](v1-technical-design.md#ci-coverage-and-home-server-acceptance)
