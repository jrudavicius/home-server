# Seedbox technical design

Status: Agreed on 2026-12-03. Implementation and release validation are pending.

Implementation specification: [GitHub issue #14 — Implement the private Transmission seedbox](https://github.com/jrudavicius/home-server/issues/14).

This document records the agreed architecture and operating contracts for the [seedbox PRD](seedbox-prd.md). The implementation specification is tracked in GitHub Issues under the [repository workflow](agents/issue-tracker.md). The PRD defines required outcomes; this document explains how the selected implementation must satisfy them. Use the terms in the [glossary](../GLOSSARY.md).

## Scope and evidence

Retain unmodified Transmission 4.1.3, which the owner reports is permitted by a required private tracker. Add a focused control service, targeted changes to the existing Transmission web interface, and infrastructure configuration. Prefer existing Transmission, OpenSSH/SFTP, WireGuard, Proton VPN, restic, systemd/cgroups, and Discord capabilities to additional applications.

The owner approved these concrete scope amendments after source inspection:

- TRACK-02 requires authorized-tracker announcements and suppression of DHT, peer exchange, and local discovery for private torrents. It does not promise full BEP 27 conformance, single-tracker operation, disconnect-on-switch, or tracker-exclusive provenance for every learned or resumed peer endpoint.
- Private torrents use uploaded .torrent files. Magnets are for public torrents because the private flag is unavailable before metadata acquisition.
- Inputs require a BitTorrent v1 representation: v1 torrent files, hybrid files through their v1 metadata, and public magnets with a v1 identifier. Pure v2 is excluded.
- Completion and automatic recovery relying solely on HTTP(S) web seeds are excluded because Transmission 4.1.3 has a known capped-transfer stall. Incidental webseed traffic still requires VPN protection and aggregate bandwidth enforcement.
- Saving submitted .torrent files is automatic, without a separate save step.

These amendments do not remove the remaining privacy, recovery, queue, retrieval, preservation, or coexistence guarantees. The [scope ADR](adr/0003-retain-transmission-with-scoped-private-guarantees.md) records the protocol trade-off.

### Existing deployment assessment

Repository inspection and read-only Pi inventory on 2026-12-02 establish the following. They are evidence about the candidate deployment, not release acceptance results.

| Area | Reuse | Missing or requiring validation |
| --- | --- | --- |
| Host and storage | Raspberry Pi 5, four cores, approximately 8 GiB RAM; existing approximately 4 TB ext4 USB content disk | Enroll filesystem UUID and hardware identity; enforce reserve and mount guards. Approximately 3.66 TB was available when inspected. |
| System storage | Approximately 60 GB USB ext4 system disk, approximately 42.7 GB available at inspection | Separate native profile, control records, saved torrent files, and staging from content; enforce system-space holds. |
| Torrent deployment | Repository Compose uses LinuxServer Transmission 4.0.6, protected egress bridge, internal UI bridge, and password secret | Pin an immutable arm64 image whose daemon is exactly 4.1.3; add controlled lifecycle and policy boundary. No Transmission or Plex containers existed at inspection; do not assume the historical deployment is current or that old state is absent. |
| Privacy and private access | Host Proton guard, separate Netcup WireGuard path, nftables guard renderer and startup ordering | Guard presence was observed, not revalidated for this release. Add lease-aware incoming forwarding and test every launch/reconnection path. |
| File consumers | Existing Plex integration and shared media layout | Make content access read-only for Plex and retrieval; configure supported SFTP workflows. |
| Resources | cgroup v2 and suitable kernel capabilities | Memory accounting was disabled by a boot option; PSI was compiled but disabled. Enable both and validate after a planned reboot. Current mq-deadline scheduling does not establish useful weighted I/O priority by itself. |
| Backup and alerts | Existing management/OpenBao backup and notification patterns | Those do not establish seedbox state backup or delivery during Pi Proton failures. Add restic state checkpoints and independent Netcup monitoring/dispatch. |
| Tests | Compose validation, disposable service smoke tests, notification sink, private-access tests, and Linux network-namespace guard tests | Extend these boundaries for the seedbox contracts. |

No real private-tracker access, owner torrent inspection, performance benchmark, storage fault injection, or seedbox deployment was performed during design. The tracker prohibits AI agents: its policy and actual compatibility checks are owner-run, with only results reported.

## Architecture and responsibility boundaries

The existing host-wide VPN architecture and independent management route remain in place. See [ADR 0001](adr/0001-retain-host-vpn-and-independent-management.md). The separate run-intent boundary is recorded in [ADR 0002](adr/0002-separate-run-intent-from-client-status.md).

```mermaid
flowchart LR
    Owner["Owner: Mac / iPhone"] -->|WireGuard| Private["Netcup private access"]
    Private --> Web["Authenticated web UI / control service"]
    Private --> SFTP["SFTP"]
    Web --> Tx["Transmission 4.1.3"]
    Tx --> Guard["Host VPN guard"]
    Guard --> Proton["Proton VPN / forwarded peer port"]
    Proton <--> Internet["Trackers and peers"]
    Tx <--> Content["Enrolled content disk"]
    Content -->|read only| SFTP
    Content -->|read only| Plex["Plex"]
    Web --> State["System disk: intent, native profile, saved files"]
    Tx --> State
    State -->|encrypted checkpoints| Backup["Netcup restic repository"]
    Monitor["Netcup monitor"] -->|private health checks| Web
    Monitor --> Discord["Discord"]
```

The diagram separates data paths from operational dependencies. Saved torrent files are also exposed through private SFTP, with separate deletion access. Native profile files and secrets are never exposed through the retrieval service.

| Boundary | Responsibility |
| --- | --- |
| Transmission | BitTorrent protocol, native transfer statistics, content verification, native resume data and ordinary queue/transfer machinery |
| Control service | Supported owner commands, durable run intent and waiting order, strict admission, safeguard holds, automatic upload copy, protected settings, operation reconciliation and UI explanations |
| Host lifecycle and network supervisor | Protected launch, intended-device checks, VPN/lease/firewall/container reconciliation, bounded recovery and resource enforcement |
| OpenSSH/SFTP and Plex | Existing file workflows; read-only downloaded content, separate saved-file access |
| Checkpoint and restic jobs | Coherent native/control checkpoint, encrypted off-host persistence, retention, integrity and restore evidence |
| Netcup monitor and dispatcher | Independent observation, incident state, redaction, durable delivery retries and recovery notifications |

The control service is a policy boundary, not a second torrent engine or a replacement media application. Reuse the existing web interface and native statistics; add only the UI affordances required by the agreed workflows.

## Owner workflows and durable state

### Command boundary and recovery

All supported mutations pass through the control service. Keep the native RPC endpoint private to that service; disable watch-directory ingestion and other automatic mutation paths that bypass it. Reject force-start, per-torrent bandwidth exemptions, and settings that defeat the two-download limit or required protections. Administrative bypass is not a supported owner workflow.

Persist accepted mutations before acknowledging success. Use a durable transactional store or journal with stable torrent identity, retained-instance generation, operation identifier and order; do not identify durable work solely by Transmission's transient numeric IDs. Persist run intent, waiting order, membership, file selection/location decisions, global limits and pending operations needed to reconcile an interrupted command. Transmission remains authoritative for native transfer accounting and verified content.

Separate an owner's explicit stop from a safeguard hold. An owner may stop a torrent while it is already held, and that newer intent must survive recovery. Resume only when run intent permits it, all applicable holds have cleared, and queue eligibility permits admission. An uncertain or failed state write must not be reported as a successful durable command.

Every daemon/container start, deployment, restart and restore starts paused and passes through the same reconciliation boundary. A native restart policy must not bypass that boundary. Failure of required safety supervision leaves affected activity held, rather than inferring permission from a native running flag.

Routine recovery reuses valid resume state and surviving content; it does not recheck the entire collection indiscriminately. Its five-minute clock starts when VPN protection and the required original storage are available, even if incoming port allocation remains degraded. Measure both eligibility/admission and actual progress with available controlled peers. Explicit rechecks, corrupt state, replacement storage and reinstallation use the separate recovery workflow and must be visible to the owner.

### Queue, selection and seeding

- Permit at most two downloading torrents. Disable stalled-download exemptions and reject forced starts. Selected-file-complete torrents that are only seeding do not consume download slots.
- Store the owner's waiting order durably. Reordering does not interrupt active downloads. Paused torrents retain their position and remain ineligible until the owner allows them to run.
- Uploaded multi-file torrents start paused for file selection. No content is fetched before the owner has selected files and started the torrent.
- Show selected-file completion separately from whole-torrent completion. Disable automatic ratio-, idle- and time-based stopping by default; available content continues seeding subject to holds and deliberate stops.
- Changing wanted files on a partial seed can turn it into a downloader. Stop and confirm before such changes, location association or verification; then readmit through the same queue. A seed gaining missing wanted data joins the waiting queue without preempting active downloads.
- Verification never overrides run intent or the concurrency limit. Stop/recheck/start operations must account for native automatic-start behavior; a deliberately stopped torrent remains stopped.
- Associate existing complete or partial content within the enrolled storage, verify it, and reuse verified pieces. Only missing or invalid pieces required for selected files are transferred. Piece-boundary behavior follows the native torrent format.

Use native transfer totals, ratios and tracker data. Preserve tracker grouping/filtering in the computer and phone web workflows; account ratio remains an owner check on tracker websites.

### Saved torrent files: automatic, ordinary files

Save the original uploaded bytes once into an independent plain folder at the existing upload boundary. Publish a complete file atomically and durably before acknowledging success or allowing an add that would lose the promised copy. If saving fails, report failure and do not silently proceed without preservation. If the native add fails after saving, preserve the saved file and report the add failure.

There is no separate Save button, metadata catalog, reconstruction service, background mirror, or repopulation from the native profile. The folder is the authoritative listing. Use safe filenames with a collision-resistant suffix; do not overwrite by infohash alone because different outer metadata can share an infohash. Byte-identical uploads may share a saved copy.

Removing a retained torrent or its downloaded content never deletes the saved file. Explicit deletion through the supported SFTP client deletes the live saved copy. Replaying a completed upload request must not recreate it; a new deliberate upload may save it again. Generated metadata for public magnets is not an additional export feature in this release.

Transmission's own metadata copy remains part of its native profile backup, but cannot supply independent retention: native removal deletes that copy even when downloaded content is kept. The source findings are listed below.

### Removal and reuse

Removal defaults to keeping downloaded content. Content deletion is a separate explicit choice, explaining the loss of seeding availability and possible effects on Plex or other consumers. Deleting a saved torrent file is a different action.

Journal destructive operations with the retained-instance identity and a bounded, validated content scope. Native removal can succeed while individual file deletions fail; report incomplete deletion and remaining content. A retry must not delete unrelated or newly associated files after a crash or re-add. Never infer a new destructive action merely from stale paths.

## VPN protection and incoming connectivity

Retain the host default-deny VPN guard, the dedicated protected Transmission bridge, and the internal control/UI network. Torrent peers, tracker requests, name lookups and incidental webseed requests use Proton. Disable IPv6 unless an equally protected path is deliberately implemented and validated; the first release uses the existing IPv4 protection strategy. Permit only the exact underlying WireGuard transport exceptions needed by the host; no application fallback route or unprotected DNS window is allowed.

Keep private management, retrieval, checkpoint transport and Netcup observation on the separate WireGuard management route. A Pi Proton outage must not remove this path or prevent Netcup from dispatching its alert.

### Forwarding reconciliation

Use Proton's supported NAT-PMP forwarding flow and a supervised lease state machine. Request TCP and UDP mappings, honor returned ports and lifetimes, and require matching mappings for full incoming readiness. Proton documents 60-second requests with renewal approximately every 45 seconds; use the actual returned lifetime as the authority. A failed renewal does not invalidate an unexpired lease.

Coordinate a generation of VPN identity/address, valid lease, container binding, native peer port and firewall permission:

1. Withdraw obsolete incoming permission before changing the binding.
2. Keep the daemon paused while recreating its container with the current VPN-side address and peer port published for TCP and UDP.
3. Confirm the native listener and effective protected rules, then readmit eligible torrents.
4. Reconcile again after VPN identity/address changes, assigned-port changes, lease expiry, firewall reload, container recreation or supervisor restart.

Ordinary successful renewal does not restart the daemon. A changed address or port uses controlled recreation, not a Compose restart that leaves old environment and port mappings in place. Do not rely on an RPC success response to prove that a port change was announced; exercise actual incoming data after reconciliation and respect native tracker announce timing.

A Docker binding to a VPN address is not sufficient interface isolation. Explicitly allow peer ingress only from the Proton interface to the current Transmission endpoint/port, and reject that peer port from LAN, management and other bridges before broader allow rules. UI, RPC, SFTP and metrics are never published as peer services.

Integrate dynamic permission with the existing atomic guard renderer and its lock. Expired or stale generations must not be resurrected by a firewall refresh; timed permission must expire no later than its lease. Do not add a competing script that races the renderer or rewrites unrelated Docker tables.

If incoming allocation fails but VPN protection remains valid, continue protected outgoing activity, show degraded incoming readiness, and alert after five minutes. Close expired incoming permissions. Protection failure itself still stops transfers with no fallback.

## Private authenticated access and retrieval

Use the existing Netcup WireGuard private-access path from both home and away. Authenticate web management and file retrieval; expose neither publicly. Keep native daemon credentials and profile data inaccessible to file users.

Supported file clients are Cyberduck on Mac and Secure ShellFish Pro on iPhone. The documented workflow uses resumable SFTP transfer on Mac and the iPhone app's offline/Keep Downloaded workflow, reopening in the foreground after interruption when necessary. Do not promise unrestricted iOS background execution. Verify the actual installed versions and supported paid feature before release.

Downloaded content is read-only to retrieval and Plex so using a file cannot remove or modify data required for seeding. Use native incomplete/completed storage handling on the enrolled disk and document which completed files are ready to use.

Saved torrent files are a separate exposed folder with explicit deletion access through the same supported file client. Use a retrieval identity distinct from the service writer, keep published file contents read-only to that identity, and grant the directory access needed for explicit removal. Apply permissions per path or use a separate archive connection in that client: OpenSSH's global read-only SFTP mode would also prohibit saved-file deletion. Do not expose the native configuration directory merely to make saved files accessible.

A resumed retrieval must reuse already received bytes, remain authenticated, produce a matching final checksum and leave the source available for seeding. Validate it on both devices, at home and remotely.

## Storage safeguards

Use the existing ext4 content disk; no reformat or replacement purchase is assumed. Place the native profile, durable control state, saved torrent files and checkpoint staging on system storage.

Enroll the intended content filesystem UUID and stable device identity, and verify both before every launch and recovery. A different device at the same path is a replacement, not the returned original. Explicit recovery is required before accepting it.

Prevent fallback writes with layered controls: required mount/identity checks, mount-aware service ordering, non-writable underlying mountpoints, unprivileged workload permissions, and container bind creation that does not silently create missing host paths. Verify actual mounted identity inside the workload as well as on the host. A physical disconnect can produce I/O errors while a mount still exists; handle these as storage loss. Recreating the container may be required after remount because its old bind can remain attached to the old filesystem.

| Safeguard | Agreed threshold or behavior |
| --- | --- |
| Content free-space floor | Preserve at least 50 GiB free under the supported workload |
| Download hold | Activate below 70 GiB free |
| Download recovery | Clear the space hold only above 80 GiB free |
| Healthy low-space disk | Continue seeding where other prerequisites permit |
| Missing, wrong, read-only or failing content disk | Hold all affected transfer activity; preserve recoverable system-disk state and alert |
| System-disk space | Hold torrent activity and block new additions below 5 GiB free; recover above 10 GiB |
| Automatic deletion | Disabled |

Combine early stopping with an ext4 allocation backstop and bounded in-flight writes. Configure reserved space with headroom above the 50 GiB product floor, and prevent the workload from using reserved blocks through privileged identity or capabilities. A reserved-block count is not by itself proof of the free-space guarantee: validate filesystem metadata allocation, already-issued writes and all permitted writers. Use total filesystem free space and user-allocatable space correctly; do not subtract the reservation twice.

Reject unsafe writes when durable control state cannot be maintained. Keep logs and staging bounded. Storage failures must not erase owner intent or silently rewrite an enrolled identity.

## Backups and recovery

Use encrypted restic state backups on Netcup. Verify capacity and permissions for the chosen repository and retention before enabling the schedule. Keep the restic recovery password accessible independently of the Pi and the backup host, and document how to obtain the other credentials needed for recovery.

Each hourly checkpoint includes the matching native profile, durable intent and waiting order, settings and required configuration, pending-operation state, saved torrent files and backup manifest. Downloaded content is excluded.

Cleanly stop the daemon without issuing owner-pause commands, capture a coherent local checkpoint, and restore eligible activity before uploading it off-host. The local interruption targets 60 seconds and has a 120-second timeout. A timed-out or incomplete capture is not a successful backup; use bounded recovery and alerting. Keep the control interface available to explain maintenance and preserve owner commands that arrive during it.

Coordinate control-state capture with the native stopped generation. Saved files are immutable after automatic publication; owner deletion can race capture, so handle disappearance explicitly and never turn a deletion into repopulation. Older encrypted snapshots may retain an explicitly deleted live copy until retention expires. Validate this interaction with the supported SFTP deletion workflow.

Retention is 24 hourly, 7 daily, 4 weekly and 3 monthly recovery points. Monitor the capture time of the latest successfully persisted off-host checkpoint, not merely the last job start. Under successful hourly operation, system-disk loss can lose approximately one hour plus upload/completion time; failed backups increase that exposure.

Routine recovery uses the current durable run intent and does not resume owner-stopped torrents. Reinstallation restores into a held state: the owner reviews recovered state, enrolled storage and surviving content before allowing activity. Replacement storage also needs an explicit recovery process and selective verification/re-download.

Do not automatically load legacy or inconsistent native resume filename mappings. Transmission 4.0.x-to-4.1.x migration involving empty files has a documented corruption hazard that a simple recheck does not repair. Quarantine suspect state for explicit recovery. Fresh 4.1.3 torrents containing empty files remain supported and require synthetic restart/restore tests.

## Resource sharing and bandwidth

The planning workload remains 100 retained torrents and at most two downloads. Initial controls are:

| Control | Initial setting |
| --- | --- |
| Global torrent download limit | 4,000 kB/s |
| Global torrent upload limit | 500 kB/s |
| CPU maximum | Two cores' worth of CPU time |
| Memory soft / hard limits | 1 GiB / 2 GiB |
| Content-disk read / write ceilings | 20 MiB/s / 10 MiB/s |
| Hold recovery | At least 60 healthy seconds before restoring eligible activity |

Use native global rate controls and enforce inheritance for every torrent. Persist the owner's requested upload and download ceilings independently from temporarily reduced effective limits. Turtle/alternate mode or per-torrent exemptions must not bypass the policy. Normalize restored settings and test the known 4.1.3 per-direction inheritance setter issue.

The controller reduces effective transfer limits under sustained contention and temporarily holds torrent work if reduced limits are insufficient. Preserve run intent and waiting order. Use measured host/cgroup pressure and foreground responsiveness to set and record trigger thresholds during Pi qualification; the fixed ceilings alone do not prove that the workload yields. Restore activity with hysteresis rather than repeated stop/start oscillation.

Enable kernel memory accounting and PSI, then verify the effective cgroup hierarchy and I/O controls after reboot. Keep safety/control/notification work outside the constrained torrent workload. Use effective disk rate ceilings with the current scheduler rather than assuming I/O weights provide prioritization. Checkpoint upload must also yield to foreground services while retaining the agreed schedule and visible backup-age accounting.

The initial values may be tuned against measurements, but the acceptance targets below cannot be silently relaxed. Record the final deployed controls and measurements. CPU, memory and disk isolation do not by themselves establish WAN fairness.

### Acceptance measurements

| Measurement | Acceptance |
| --- | --- |
| Aggregate bandwidth | With sufficient demand, payload transfer rate is at most 105% of each configured limit over five minutes, following 30 seconds settling; test each direction independently, restart and a limit change. VPN/protocol overhead is measured separately. |
| Foreground baseline | Ten minutes with the same foreground workload and network route, without torrent traffic |
| Loaded run | Thirty minutes with 100 retained torrents, demand for two downloads and meaningful seeding, one Plex direct-play stream at up to 20 Mbit/s, one large SFTP retrieval, normal management and one state backup |
| Management | Private-path response p95 at most two seconds, with no failures |
| Plex | Playback starts within five seconds and has zero rebuffering |
| SFTP | At least 80% of the equivalent foreground-only, same-route baseline |
| Stability | No OOM kills or unintended service restarts |
| Routine recovery | Previously running eligible activity resumes within five minutes after protection and original storage return |
| Incoming recovery | External TCP and UDP/uTP peer data work after initial setup and changed VPN address/assigned port; record restoration time and require it within the recovery window once protection and a valid allocation are available |

Safeguard-induced reductions or pauses are expected evidence of yielding, not permission to remove offered torrent demand from the benchmark. Report offered workload, actual admission, effective limits and hold periods. Transcoding and multiple simultaneous Plex streams are not capacity promises for this release.

## Notifications and failure coverage

Run observation, incident state and Discord dispatch on Netcup over the private management route. A local safety hold does not depend on Discord succeeding.

| Condition | Trigger |
| --- | --- |
| Protection invariant failure | Immediately on detection |
| Persistent VPN failure | Two minutes |
| Low, missing, wrong or failing storage | Immediately when the condition/hold is detected |
| Missing Pi telemetry | 90 seconds |
| Incoming forwarding unavailable | Five minutes |
| Routine recovery deadline missed | Five-minute recovery deadline |
| Backup capture age | Warn after 75 minutes without a sufficiently recent successfully persisted checkpoint |
| Actionable tracker rejection | First classified error requiring owner action |
| Transient tracker trouble | Repeated failed announces spanning at least 15 minutes without success |

Do not force extra tracker announces merely to accelerate a health check. Monitor controller/process health as well as the Pi heartbeat so a live host cannot mask a failed control boundary. Bound checks and avoid cascade spam when one known root cause explains several symptoms.

Send an incident-open notification, a reminder after 30 minutes, then every six hours while unresolved, plus recovery. Persist the outbox and incident identity on Netcup. Request Discord delivery confirmation, honor rate-limit retry instructions, retry transient failures with bounded backoff, and expose permanent delivery failures privately. When Netcup and Discord are available, deliver within 60 seconds after the configured trigger.

Messages contain affected function, duration, current effect and owner action, with an opaque reference for private troubleshooting. Omit torrent names, file paths, hashes, tracker URLs/passkeys, raw tracker errors and credentials; disable accidental mentions. Do not forward raw native logs to Discord.

Bound planned-checkpoint suppression to the expected daemon interruption; privacy, storage and host failures remain actionable during maintenance. Netcup or Discord outages defer delivery; this release has no independent service that can notify during Netcup's own outage.

## Verification plan and requirement coverage

The owner accepted the testing boundaries and measurement windows on 2026-12-03. Test observable behavior, not a mirror of implementation functions or configuration text alone.

1. Extend the existing disposable service smoke-test approach with real Transmission 4.1.3, the supported control interface/web workflows, SFTP, temporary storage, a backup target and notification sink. Use controlled synthetic public/private torrent metadata, trackers and peers. Exercise faults and recovery through supported interfaces.
2. Extend the existing Linux network-namespace guard tests for actual kernel routing/firewall behavior, incoming interface isolation, lease expiry/reassignment, guard reload and restart ordering. These form the additional boundary that application-only tests cannot prove.
3. Perform the Pi and external-service release checks separately. Owner-only private-tracker checks and actual Mac/iPhone workflows are explicit manual gates.

| PRD requirement | Design coverage | Required evidence |
| --- | --- | --- |
| PRIV-01 | Protected peer traffic | Kernel tests and Pi external address/capture checks |
| PRIV-02 | Default-deny startup and loss handling | Startup, outage, reconnection and lifecycle fault tests |
| PRIV-03 | Protected tracker, DNS and incidental webseed traffic | Protocol fixtures, DNS/IPv6 escape attempts and external capture |
| PEER-01 | Lease-aware incoming forwarding | Lease fault tests plus real Proton external TCP and UDP/uTP data |
| USER-01 | One authenticated owner | Supported-interface authorization checks |
| TRACK-01 | Selected client and scoped formats | Synthetic interoperability plus owner-only tracker acceptance |
| TRACK-02 | Authorized announces; private DHT/PEX/local suppression | Mixed private/public fixtures across restart/reconnection |
| ADD-01 | Desktop/mobile upload and public magnets | Browser workflows and unsupported-format errors |
| ADD-02 | Paused selection and dual completion | Zero preselection content traffic; partial-selection download and seeding |
| META-01 | Automatic independent saved files | Exact-byte retrieval, removal independence, explicit deletion, retry and restore |
| CONTROL-01 | Durable run intent | Stop during a hold, interrupted commands and immediate process/host recovery |
| QUEUE-01 | Durable order and strict admission | Reorder, restart, forced-start rejection, selection/recheck transitions, never more than two |
| SEED-01 | Native seeding with automatic stopping disabled | Whole and selected completion, limits reached, explicit stop preservation |
| ACCESS-01 | WireGuard plus authenticated web/SFTP | Home/remote access and unauthenticated denial |
| FILE-01 | Read-only retrieval/Plex content | Concurrent use while seeding; failed write/delete attempts |
| FILE-02 | Keep-content default and explicit deletion | Default removal, warning/confirmation and interrupted/partial deletion |
| FILE-03 | Controlled association and verification | Complete/partial/damaged fixtures, valid-piece reuse and pause/queue preservation |
| FILE-04 | Supported SFTP resume | Mac/iPhone interruptions at home/away, byte reuse, checksum and source preservation |
| RESOURCE-01 | Staged reductions/holds and host controls | Contention injection plus measured Pi foreground responsiveness |
| BANDWIDTH-01 | Durable independent aggregate ceilings | Five-minute windows, per-direction changes, restart and bypass rejection |
| SCALE-01 | 100 retained, at most two downloads | Loaded Pi benchmark plus privacy/management/recovery at scale |
| STORAGE-01 | Early stop and allocation backstop | Reserve-pressure fixture and actual filesystem floor validation |
| STORAGE-02 | Enrolled identity and no fallback | Missing/writable underlying path, I/O loss, same-device return and replacement tests |
| RECOVERY-01 | Intent-aware bounded reconciliation | Mix running/stopped/held torrents; timed recovery and failure notification |
| RECOVERY-02 | Coherent encrypted checkpoints | Empty-environment restore, saved files, queue/settings/counters and surviving content |
| STATS-01 | Native totals/ratio/tracker filtering | Desktop/mobile display against known fixture transfer accounting |
| ALERT-01 | Independent Netcup delivery | Trigger, deduplication, retry, redaction, maintenance and real failure delivery |

Include adversarial operation ordering: owner stop during a hold, removal/re-add before replay, native crash after command acceptance, selected seed becoming a downloader, recheck auto-start, saved-file deletion during upload retry/checkpoint, and firewall refresh after lease expiry.

Pi/external qualification must cover boot/reboot, actual storage disconnection and replacement, space-floor enforcement, real VPN drop/reconnection with changed address or port, Netcup capacity and encrypted restoration, Discord delivery during Pi Proton/storage failures, and the coexistence run. Record exact software versions, routes, fixture sizes, timestamps and measurements. A listening-port probe alone does not demonstrate incoming BitTorrent data, and an API returning success does not establish durable intent or successful file deletion.

Release is blocked by a failed required check. If a concrete incompatibility remains, report it and obtain an explicit scope/design change rather than claiming validation or relaxing the PRD implicitly.

## Out of scope

In addition to the concrete Transmission-related exclusions above:

- Tracker-specific automatic stopping, accumulated seeding-time display and integrated account-ratio statistics.
- Selective-file setup before magnet content downloading; magnets are public whole-torrent workflows.
- Automatic torrent discovery/submission, advanced scheduling and automatic queue priority.
- Scheduled, per-torrent or per-tracker bandwidth controls.
- Multiple administrators or separate owner collections.
- Bulk downloaded-content backup or guaranteed recovery after content-device failure.
- Transcoding or multi-stream Plex capacity guarantees.
- A separate archive application, native-engine fork, or background metadata mirror.
- An independent monitor for Netcup's own outage.

Ticket decomposition, implementation and deployment follow this design/specification session.

## Primary references

These sources explain the assessed constraints and available mechanisms; release checks still validate the selected packaged version and deployed environment.

- [Transmission 4.1.3 source](https://github.com/transmission/transmission/tree/4.1.3), including its [RPC contract](https://github.com/transmission/transmission/blob/4.1.3/docs/rpc-spec.md).
- [Native metadata removal](https://github.com/transmission/transmission/blob/4.1.3/libtransmission/torrent.cc#L728-L809), [saving uploaded bytes](https://github.com/transmission/transmission/blob/4.1.3/libtransmission/torrent-ctor.cc#L45-L59), and [watch-directory handling](https://github.com/transmission/transmission/blob/4.1.3/daemon/daemon.cc#L187-L271).
- [BEP 27](https://www.bittorrent.org/beps/bep_0027.html), with tagged source evidence in [ADR 0003](adr/0003-retain-transmission-with-scoped-private-guarantees.md).
- Upstream fixes for [legacy empty-file resume mappings](https://github.com/transmission/transmission/pull/9165), [bandwidth inheritance setters](https://github.com/transmission/transmission/pull/9154), and [capped webseed stalls](https://github.com/transmission/transmission/pull/9146). These fixes are evidence about 4.1.3 limitations, not authorization to upgrade the chosen daemon.
- [LinuxServer Transmission documentation](https://docs.linuxserver.io/images/docker-transmission/).
- [Proton manual port forwarding](https://protonvpn.com/support/port-forwarding-manual-setup) and [NAT-PMP lifetime rules](https://www.rfc-editor.org/rfc/rfc6886#section-3.3).
- [Docker port publishing](https://docs.docker.com/engine/network/port-publishing/), [nftables interaction](https://docs.docker.com/engine/network/firewall-nftables/), and [Compose restart semantics](https://docs.docker.com/reference/cli/docker/compose/restart/).
- [OpenSSH SFTP permissions](https://man.openbsd.org/sftp-server), [Cyberduck transfers](https://docs.cyberduck.io/cyberduck/transfer/), and [Secure ShellFish offline folders](https://secureshellfish.app/help/offline-folders).
- [systemd resource controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html), [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html), [PSI](https://docs.kernel.org/accounting/psi.html), and [ext4 reserved blocks](https://man7.org/linux/man-pages/man8/tune2fs.8.html).
- [restic backup](https://restic.readthedocs.io/en/stable/040_backup.html), [restore](https://restic.readthedocs.io/en/stable/050_restore.html), and [retention](https://restic.readthedocs.io/en/stable/060_forget.html).
- [Discord webhook execution](https://docs.discord.com/developers/resources/webhook#execute-webhook).
