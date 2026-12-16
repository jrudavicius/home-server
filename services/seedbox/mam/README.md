# MaM authorization

On the private Home Server landing page, open **MaM authorization** and sign in with the torrent client's owner credentials. The read-only page at `https://seedbox.homewherever.duckdns.org/mam/` shows the validated last contact, its age, next scheduled contact, owner action and tracker results. **Seedbox** continues to open the stock client at `https://seedbox.homewherever.duckdns.org/`. **Manage Mousehole cookie** opens Mousehole's own password-protected dashboard at `https://mousehole.homewherever.duckdns.org/web/`.

## Provision in the #28 window

1. Keep the push-to-main deployment trigger paused while provisioning. Confirm this Home Server will be the account's **only automatic Dynamic Seedbox IP updater**. Stop previous Mousehole instances, scripts and reconnect hooks on every device. The owner can browse MaM from a separate connection.
2. Install and verify the host-managed Proton guard before starting either internet-facing service. The torrent client and Mousehole use the same external `seedbox_vpn` bridge as their default route, explicit `TORRENT_CLIENT_DNS` and disabled IPv6. Their second bridge, `seedbox_ui`, is internal. Traefik connects over this bridge. The worker has only the internal bridge and a restricted RPC socket. Check routing from the containers with `ip -4 route show default` and compare the gateway with `docker network inspect seedbox_vpn`. Verify `net.ipv6.conf.all.disable_ipv6=1` and the configured Docker DNS address on both. [Host guard and deployment order](../../../host/portable/README.md)
3. Prepare [private HTTPS and DNS](../../../stacks/entrypoint/README.md) for `mousehole.homewherever.duckdns.org` on the owner's Mac and iPhone. Resolve it to the Pi's current LAN address at home and `10.77.77.2` over Netcup when away. Use the private HTTPS listener on port 443. The dashboard uses absolute paths for assets and API calls. Traefik routes the dedicated hostname on that listener, and Mousehole allows that Host and browser Origin. The service and loopback names in its Host list support the worker and built-in health check. Health and metrics are available inside the stack. No Mousehole or RPC port is published on the host.
4. Obtain the public exit from inside the protected torrent client using the owner's trusted IP-echo service, for example `docker compose exec -T torrent-client curl -4fsS "$OWNER_IP_ECHO_URL"`. Use the public address the service reports. Using this **Seedbox Proton exit IP**, create a **dedicated API session** in MaM. Select **ASN** locking, enable **Allow Session to set Dynamic Seedbox**, label the session, and copy its `mam_id` value. The account and session belong to the owner. [Session setup for v0.6.0](https://github.com/t-mart/mousehole/blob/v0.6.0/docs/getting-your-cookie.md)
5. Prepare the following directories and files on the Pi. Keep credentials outside Git, Komodo variables, shell arguments, command history and logs. A password manager or a non-echoing local prompt can write values directly to the restricted files. The updater and worker run as UID/GID 1000. Use root-owned secret directories with mode `0700` and files readable by the intended container identity, for example `root:1000`, mode `0440`. Apply equivalent restricted read access to the existing torrent-client password file. Docker mounts the individual files read-only.

| Default location | Contents |
| --- | --- |
| `/srv/server/secrets/mam/seed` | Initial dedicated `mam_id` value only |
| `/srv/server/secrets/mam/password` | Strong, unique Mousehole browser password |
| `/srv/server/secrets/mam/token` | Independent, high-entropy Mousehole API token for the worker |
| `/srv/server/secrets/mam/tracker-policy.json` | Exact tracker hosts and the owner's confirmation of coordinated writers |
| `/srv/server/config/mam/mousehole` | Directory owned by `1000:1000`, mode `0700`. Contains the active plaintext cookie and contact history |
| `/srv/server/config/mam/recovery` | Separate directory owned by `1000:1000`, mode `0700`. Contains the worker's durable SQLite state |

Keep the owner username in `TORRENT_CLIENT_USERNAME` only. After rotating it, refresh the bootstrap configuration and recreate the torrent client. Its startup script atomically writes the username with mode `0400` on the private RPC volume. The worker reads it for each status and RPC request. Verify the previous login is rejected and the new login works on both private pages.

The Compose settings `MAM_SECRET_PATH` and `MAM_STATE_PATH` select alternative parent directories. For managed deployments set both non-secret paths in [Komodo variables](../../../komodo/variables.toml) and sync the Seedbox stack. For manual Compose deployments use the private .env file. The existing `TORRENT_CLIENT_USER_PASSWORD_FILE` supplies the RPC password. Protect backups of both state directories and secret files. Stop the corresponding service for a consistent cold backup. Restoring an old Mousehole backup can restore an obsolete cookie.

Populate the policy from the complete tracker lists of the owner's MaM torrent metadata. Enter lower-case DNS names only. This example uses a reserved fixture domain.

```json
{"tracker_hosts": ["tracker.example.test"], "exclusive_rpc": false}
```

Set `exclusive_rpc` to `true` only after confirming every owner, script and integration that can edit, remove or replace torrents uses the guarded RPC port. The stock UI and tools using port 9091 already share that gateway. Port 9092 is private to the torrent client's loopback. Reserve the worker socket volume for these two containers. Keep any script with direct profile/socket/daemon access disabled while recovery is enabled. Transmission's watched directory accepts new hashes and ignores retained duplicates in the pinned release. Torrent metadata must be complete before recovery. Any enabled daemon torrent hook, uncertain writer or declared bypass suspends assisted recovery. Set the policy to `false` **before** introducing a bypass. Recreate the worker after replacing a bind-mounted policy or credential file by rename.

Deploy entrypoint first, then the Seedbox in the agreed window. The client recreation briefly interrupts torrent traffic while its gateway starts. The retained client profile and downloads stay mounted. Mousehole v0.6.0's pinned image index includes arm64 manifest `sha256:3172f1d37570cedcc1e9429d6ee25c8f707692715a3c82838e01bd11564f309d`. A freshly started updater immediately contacts MaM. [Compose pins and mounts](../docker-compose.yml)

## Timing, evidence and repair

Mousehole seeds the cookie only when its state file is absent. Each contact persists its outcome and any rotated cookie from `Set-Cookie`. Change an existing cookie through **Manage Mousehole cookie**. Replacing the seed file alone only affects a future first initialization. Upstream login sessions can require another browser sign-in after recreation.

Mousehole contacts at startup, after a manual update or cookie replacement, and approximately 300 seconds after each automatic attempt finishes. The request timeout is ten seconds. MaM enforces the rolling account-wide hour between accepted IP changes. A throttle survives updater recreation and uses the ordinary contact cycle. Record elapsed request time, remaining cooldown and subsequent tracker behavior separately. Further IP changes, an outage or session repair can extend recovery.

| Private status | Owner action |
| --- | --- |
| Authorization accepted | Confirm the reported exit. Inspect the subsequent tracker announce in the stock client's **Tiers** inspector. |
| Authorization unconfirmed, HTTP 200 with `Success=false` | Check Mousehole's last response and next scheduled contact. The worker withholds recovery. |
| Authorization throttled | Let the server's IP-change limit expire and watch the next scheduled contact. |
| ASN mismatch | Manage the existing dedicated session, add the current Proton exit address to its allowed ASNs and recheck permission. |
| IP mismatch, non-API session, missing permission | Correct the locking mode, session type or Dynamic Seedbox permission. Install the corrected dedicated cookie through Mousehole if needed. |
| Invalid, revoked or corrupt session | Replace the cookie through the private dashboard. A change of VPN provider also requires owner follow-up with MaM. |
| Stale, malformed, unexpected or unreachable | Check Mousehole availability, protected egress and the last response. After 610 seconds the last contact is stale. |

The worker reads only Mousehole's cached `GET /state` on a 30-second local cycle. It waits for a new contact after startup. On a recovered authorization or changed exit it checks running torrents against the complete tracker list and a single tier. It leaves tracker-requested intervals, ambiguous waits, stopped and queued torrents to the daemon. A confirmed transport timeout can qualify for an earlier native reannounce. The daemon still checks running state and its own manual-announce gate.

The gateway orders owner writes with the worker's final check and explicit-hash dispatch. Verified read-only RPCs and static asset requests can proceed concurrently. The gateway limits the upstream response wait to 30 seconds. An uncertain write suspends assisted recovery until an orderly client recreation. On first startup the worker migrates earlier SQLite phase labels to stable identifiers in one transaction. This preserves retry deadlines and attempt history when display text changes. Each launch of the supervised daemon publishes a new identifier on the private RPC volume. Routine RPC session-token renewal preserves pending work and previous attempts. On restart, the worker compares the last completed announce time and result with its durable record, including same-exit failures missed while offline. A positive RPC reply alone leaves the result pending. A newer tracker completion supplies the outcome. An uncertain reply stays under observation. A proven gate deferral gets bounded retries while authorization and eligibility still hold. A later failure follows Transmission's native schedule, which can extend to roughly two hours.

Use `docker compose ps` for liveness, the authorization view for the API verdict, and the per-torrent inspector for tracker evidence. The worker logs changes using fixed descriptions. Upstream Mousehole's unrestricted response text is excluded from Docker logs. If a gateway writer lost its daemon response, recovery stays suspended. After an orderly torrent-client recreation in a maintenance window, the previous writer has ended and the gateway clears its marker. Authorization and tracker errors by themselves require no client or tunnel restart.

## Owner live acceptance for #28

- At home on the Mac and iPhone, follow both private links. Repeat over Netcup, then disconnect and confirm a fresh status, state and RPC request is unreachable from away. Confirm public ingress refuses the dashboard, status, API, health and metrics.
- Browse MaM from a different connection while a MaM torrent announces, downloads and seeds on the Home Server. Record acceptance time, reported exit, then the torrent's **subsequent** announce time and successful tracker result. The owner checks MaM's Client Status page.
- During the separately agreed shared-tunnel window, change to a Proton exit within an allowed ASN. Observe physical-uplink DNS/HTTP/IPv6 before startup and during an outage, then verify the updater and torrent client share the restored Proton exit. Record last accepted change, attempt duration, any 429 and remaining wait, fresh accepted authorization, the permitted helper request or reason for native waiting, and the next completed tracker result. Keep a paused and an unrelated torrent as controls.
- Recreate Mousehole and the worker with their state mounted. Verify the refreshed session survives, the worker waits for fresh authorization, and completed recovery work does not replay. Inspect repair guidance using the fixtures. Complete the existing stock-client, ratio and seeding checks and coordinate incoming-peer acceptance with #85. Record only redacted results in [#28](https://github.com/jrudavicius/home-server/issues/28).

## Rollback

Pause the deployment trigger. From the deployed Seedbox project run `docker compose stop mam-recovery mousehole`. The stock UI and guarded RPC remain available. Torrents keep their running or paused states, Transmission uses its native schedule, and the host Proton tunnel continues running. Leave the state directories and secrets protected. The owner can revoke the dedicated API session in MaM and retire the private DNS entry.

For a full configuration revert, use the previously reviewed entrypoint and Seedbox revision in a service window. Stop the torrent client before editing its profile. Restore its RPC port to 9091 and its IPv4 bind address to `0.0.0.0` in the existing settings, preserving the profile's key spelling, ownership and permissions. Redeploy entrypoint and the client with the same profile/download mounts and host guard. Verify private login, deliberate pauses and seeding before resuming the deployment trigger.
