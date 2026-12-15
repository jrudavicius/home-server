# Seedbox Product Requirements

V1 implementation and live acceptance are in progress. [Implementation spec](https://github.com/jrudavicius/home-server/issues/14) · [Live acceptance](https://github.com/jrudavicius/home-server/issues/28)

Last updated 2026-12-11.

## Purpose

Give the owner a place to download files and keep seeding them on the Raspberry Pi Home Server. The owner manages torrents from a browser at home or away.

The technical design records the software choice, service layout, and deployment. [Seedbox v1 technical design](v1-technical-design.md)

For terms such as *torrent file*, *downloaded content*, and *torrent ratio*, see the [project glossary](../../GLOSSARY.md).

## Confirmed product scope

Home Server labels and documentation use **Seedbox** for the capability and **torrent client** for the software role. Product-specific information can use the selected product’s name.

V1 serves one owner. The owner can find **Seedbox** on the Home Server landing page, deploy it independently of Plex, and find its documentation and configuration together. They can add a `.torrent` file from any tracker in a browser and follow its progress from downloading to seeding.

| Workflow | On the home network | Away from home |
| --- | --- | --- |
| Manage torrents | Open **Seedbox** from `https://homewherever.duckdns.org/` and sign in. | Connect to the owner’s private network and use the same HTTPS addresses. |

The VPN protects the Home Server’s torrent traffic in both cases. If VPN protection is unavailable, torrent traffic stays blocked until protection returns.

## Product requirements

| ID | Requirement |
| --- | --- |
| ACCESS-01 | From any device with a browser, let the owner open **Seedbox** from the Home Server landing page and sign in at `https://seedbox.homewherever.duckdns.org/`. Keep the stock UI, assets and RPC on that HTTPS origin. Allow access on the home network. From outside the home, require a connection to the owner’s private network before sign-in. |
| ADD-01 | Accept a manually uploaded `.torrent` file from any tracker. In the client’s default view for that torrent, show its size, torrent ratio, current status, and other available details. |
| SEED-01 | When a download finishes, keep seeding the downloaded content until the owner stops the torrent. |
| PRIV-01 | Send all torrent traffic through the VPN, including peer traffic, tracker requests, and torrent-related DNS lookups. Block that traffic whenever VPN protection is unavailable. |
| CONNECT-01 | Allow other peers to initiate connections to the Seedbox through its VPN. Restore this capability automatically after a Seedbox restart or VPN reconnection. |

**MaM support under ADD-01:** After initial account setup, the owner can download and seed MyAnonamouse (MaM) torrents while browsing MaM from another internet connection. The Home Server is the account's only automatic Dynamic Seedbox IP updater. Ordinary VPN address changes within the session's configured network operators (ASNs) recover automatically. A new ASN or invalid session requires owner repair, with actionable status available through a private, authenticated interface and logs.

Authorization is attempted on an approximately five-minute cycle, subject to MaM's account-wide hourly IP-change limit, valid credentials and service availability. Once authorization recovers, request a tracker-permitted reannounce only for a torrent confirmed to be running, MaM-only and single-tier when the request is issued. If the tracker may still require a wait or a concurrent edit prevents that confirmation, let the torrent client make its scheduled retry. Other torrents keep their normal retry behavior. Preserve deliberate pauses; authorization failures must not restart the shared VPN or pause all torrents. Authorization success and a successful tracker announce are separate recovery milestones, not a guaranteed five-minute end-to-end deadline. The [technical design](v1-technical-design.md#mam-authorization-through-the-torrent-connection) records the source interpretation and integration.

## Success and acceptance criteria

Use a torrent with an available seed so the download can complete. The scenarios below define what to verify on the Home Server during implementation.

| ID | Requirement | Scenario and pass condition |
| --- | --- | --- |
| AC-ACCESS-01 | ACCESS-01 | Use a computer on the home network and a phone on home Wi-Fi with the remote-access tunnel disconnected on both. Open **Seedbox** from the landing page. Verify the torrent list requires sign-in, then sign in and refresh it. Require a trusted certificate for the landing page and the dedicated Seedbox host. After following the card, sign-in and refresh must stay on `https://seedbox.homewherever.duckdns.org`. Verify legacy HTTP paths cannot display a login, list or RPC response. Repeat from away over the owner’s private network. While away and still signed in, disconnect the private connection. The sign-in page must be unreachable and a fresh network request for the torrent list must fail. |
| AC-ADD-01 | ADD-01 | Upload a `.torrent` file from a tracker the owner chooses and start the download. In the selected torrent’s default built-in view, read its size, native torrent ratio, current status, and other available details. Observe the status change from downloading to seeding. During a partial download and again while seeding, the displayed ratio must match the client’s reported per-torrent ratio at the displayed precision. A matching zero passes for this transfer. |
| AC-SEED-01 | SEED-01 | Add a new torrent using the normal defaults. Verify that neither a ratio limit nor an idle-time limit will stop seeding. Once the download finishes, verify that the downloaded content remains in the completed directory and the torrent keeps seeding. Stop the torrent and confirm that seeding stops. |
| AC-PRIV-01 | PRIV-01 | During a protected transfer, verify that peer traffic, tracker requests, and torrent-related DNS lookups use the VPN. Begin observing the ordinary uplink before starting the Seedbox with the VPN unavailable. In a separate run, begin observing before interrupting the VPN during an active transfer. Keep observing continuously until protection returns in each run. During each outage, trigger and confirm a peer connection attempt, a tracker request, and a fresh, uncached torrent-related DNS lookup from the Seedbox. No direct torrent traffic may appear on the ordinary uplink at any point in either run. |
| AC-CONNECT-01 | CONNECT-01 | An external peer can initiate a connection and receive data from a seeding torrent through the VPN. Repeat after restarting the Seedbox and reconnecting the VPN, including when its address or assigned port changes. All connections remain subject to PRIV-01. |
| AC-ADD-01-MAM | ADD-01 | A MaM torrent announces successfully, downloads, and continues seeding while the browser uses another internet connection. After a VPN address change within an allowed ASN, record the authorization retry schedule, any remaining MaM cooldown, authorization success and a subsequent successful tracker announce separately. For a running MaM-only torrent with a single tracker tier, verify the permitted recovery reannounce. Preserve paused torrents and normal retries for other torrents. Verify session state survives updater restart and repair-required failures are visible without restarting the shared VPN or pausing all torrents. |

## Future features and deferred needs

The following needs are outside v1 and may be considered later.

- **Magnet links and file selection:** Add a whole torrent by magnet link. Add a multi-file torrent paused and choose files before downloading, including when using a magnet link. Show selected-file completion separately and keep the selected files seeding.
- **Automatic submission:** Discover and submit torrents from configured feeds using selection rules.
- **Saved torrent files:** Save submitted metadata for private retrieval and re-import. Keep each saved torrent file until the owner explicitly deletes it, even after the torrent or downloaded content is removed.
- **Private-torrent peer discovery:** Restrict announcements and peer discovery to each private torrent’s authorized trackers. Suppress DHT, peer exchange, and local discovery for that torrent at startup, after restart or reconnection, and alongside public torrents.
- **Pause, resume, removal, and deletion:** Pause, resume, or remove a torrent and preserve deliberate pauses across interruptions and restarts. Keep downloaded files by default on removal. Make deletion a separate choice that explains the effects on seeding and other consumers.
- **Queues and scheduling:** Manually order waiting downloads, preserve that order across restarts, and admit the next eligible torrent within a two-download limit, including during recovery. Leave active downloads running and deliberately paused torrents stopped when the order changes. Add advanced scheduling and automatic queue priorities.
- **Automatic seeding rules:** Set ratio and seeding-time targets by tracker. Stop when all enabled targets are met and allow per-torrent overrides.
- **Torrent and tracker statistics:** Show uploaded and downloaded totals, tracker identity, and accumulated seeding time. Group or filter torrents by tracker and show tracker account statistics alongside torrent activity.
- **Device file copies:** Copy completed files to a personal device through private, authenticated access at home or away while seeding continues. Resume interrupted copies using bytes already received.
- **Reuse of existing content:** Associate a torrent with complete or partial local files, recheck them, and reuse verified pieces. Fetch only missing or invalid data while respecting stops and queue order.
- **Use by other Home Server services:** Let another service read the original downloaded content while it seeds. Each service’s own features belong to its own requirements.
- **Workload and shared resources:** Support 100 retained torrents and up to two simultaneous downloads while preserving privacy, management access, and recovery. Reduce torrent work under contention to keep other Home Server services responsive.
- **Bandwidth controls:** Set separate aggregate upload and download ceilings in the browser and preserve them across restarts. Add scheduled, per-torrent, and per-tracker limits.
- **Free-space reserve:** Pause downloads before a configured reserve is consumed, preserve existing content, keep automatic deletion off by default, continue seeding when possible, and tell the owner when to free space.
- **Missing or replaced storage:** Hold affected transfers if the intended disk is missing at startup or lost during use. Prevent writes to a fallback disk, preserve state, and notify the owner. Resume eligible work when the original returns and require explicit recovery for a replacement.
- **Broader transfer recovery:** Beyond the incoming-connection and MaM authorization recovery required above, resume previously running, eligible torrents within five minutes of protection and storage returning after a VPN or storage outage, restart, or power interruption. Preserve deliberate stops and alert the owner if recovery fails.
- **Reinstallation and disk loss:** Restore the torrent list, queue order, settings, saved torrent files, and seeding state so surviving content can seed again. Recovering all downloaded content after a disk failure would also require a content backup.
- **External alerts:** Notify the owner through an external channel about persistent VPN failure, low or missing storage, tracker problems, or failed automatic recovery. Include the action needed.
- **Multiple administrators or collections:** Give additional users administrative access or separate torrent collections.
