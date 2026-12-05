# Seedbox Product Requirements

Status: V1 scope confirmed on 2026-12-05. Deployment validation is pending. Ready for review in [GitHub PR #18](https://github.com/jrudavicius/home-server/pull/18).

Started: 2026-12-05 for this v1 revision, from `main` at `9fe9f7d`. Last updated: 2026-12-05.

## Purpose

Give the owner a place to download files and keep seeding them on the Raspberry Pi Home Server. The owner can take a copy of the downloaded content and use it on a personal device while the Home Server continues seeding the original.

The [v1 technical notes](seedbox-v1-technical-notes.md) record the software choice and how the owner will use it. Implementation work is tracked in [issue #14](https://github.com/jrudavicius/home-server/issues/14).

For terms such as *torrent file*, *downloaded content*, and *torrent ratio*, see the [project glossary](../GLOSSARY.md).

## Confirmed product scope

V1 serves one owner. The owner can add a `.torrent` file from any tracker in a browser and follow its progress from downloading to seeding.

| Workflow | On the home network | Away from home |
| --- | --- | --- |
| Manage torrents | Sign in to the Seedbox from any device with a browser. | Connect to the owner’s private network, then sign in to the same web interface. |
| Copy completed files | Use private, authenticated file access to copy downloaded content to a personal device. | Connect to the private network and use the same file-access workflow. |

The VPN protects the Home Server’s torrent traffic in both cases. If VPN protection is unavailable, torrent traffic stays blocked until protection returns.

## Product requirements

| ID | Requirement |
| --- | --- |
| ACCESS-01 | Let the owner sign in to the Seedbox from any device with a browser. Allow access on the home network. From outside the home, require a connection to the owner’s private network before sign-in. |
| ADD-01 | Accept a manually uploaded `.torrent` file from any tracker. Let the owner inspect the torrent’s details, including its size, torrent ratio, and current status. |
| FILE-01 | When a download finishes, keep seeding the original until the owner stops the torrent. Let the owner copy the completed files to a personal device through private, authenticated file access at home or away while seeding continues. |
| PRIV-01 | Send all torrent traffic through the VPN, including peer traffic, tracker requests, and torrent-related DNS lookups. Block that traffic whenever VPN protection is unavailable. |

## Success and acceptance criteria

Use a torrent with an available seed so the download can complete. The scenarios below define what to verify on the Home Server during implementation.

| ID | Requirement | Scenario and pass condition |
| --- | --- | --- |
| AC-ACCESS-01 | ACCESS-01 | Sign in from a browser on the home network and open the torrent list. Repeat from outside the home over the private network. Both paths require authentication. Disconnect from the private network while still away and verify that the sign-in page is unreachable. |
| AC-ADD-01 | ADD-01 | Upload a `.torrent` file from a tracker the owner chooses and start the download. Open its details and read its size and torrent ratio. Its status shows when it is downloading and when it begins seeding. |
| AC-FILE-01 | FILE-01 | On the home network, authenticate to file access and copy a completed file to a personal device. Repeat from outside the home over the private network. Both copies match the original, and the torrent continues seeding. Stop the torrent and confirm that seeding stops. |
| AC-PRIV-01 | PRIV-01 | During a transfer, verify that peer traffic, tracker requests, and torrent-related DNS lookups use the VPN. Start the Seedbox with the VPN unavailable, then separately interrupt the VPN during a transfer. In both cases, torrent traffic stays blocked until protection returns. |

## Future features and deferred needs

V1 carries forward one owner (`USER-01`), the owner’s choice of public or private tracker (`TRACK-01`), private access to management and completed files (`ACCESS-01`), and VPN protection from startup through reconnection (`PRIV-01`, `PRIV-02`, `PRIV-03`). The table lists the needs outside the four v1 requirements, including deferred parts of those workflows. IDs in this section refer to the [earlier Seedbox PRD](https://github.com/jrudavicius/home-server/blob/9fe9f7df407035e0320b8621f3fc01b34faeb764/docs/seedbox-prd.md).

| Need | Intended outcome | Why outside v1 |
| --- | --- | --- |
| Magnet links and file selection (`ADD-01`, `ADD-02`, `SEED-01`) | Add a whole torrent by magnet link. Add a multi-file torrent paused and choose files before downloading, including when using a magnet link. Show selected-file completion separately and keep the selected files seeding. | V1 follows a whole torrent from manual `.torrent` upload to seeding. |
| Automatic submission | Discover and submit torrents from configured feeds using selection rules. | The owner chooses and uploads each torrent file. |
| Saved torrent files (`META-01`) | Save submitted metadata for private retrieval and re-import. Keep each saved torrent file until the owner explicitly deletes it, even after the torrent or downloaded content is removed. | The agreed copy workflow covers downloaded content. |
| Incoming peer connections (`PEER-01`) | Let an external peer initiate a connection through the VPN after startup and reconnection, including when the VPN address or assigned peer port changes. | V1 requires protected transfers. Guaranteed inbound reachability is an additional network capability. |
| Private-torrent peer discovery (`TRACK-02`) | Restrict announcements and peer discovery to each private torrent’s authorized trackers. Suppress DHT, peer exchange, and local discovery for that torrent at startup, after restart or reconnection, and alongside public torrents. | Uploading from the owner’s chosen trackers is in v1. These protocol guarantees need separate validation. |
| Pause, resume, removal, and deletion (`CONTROL-01`, `FILE-02`) | Pause, resume, or remove a torrent and preserve deliberate pauses across interruptions and restarts. Keep downloaded files by default on removal. Make deletion a separate choice that explains the effects on seeding and other consumers. | V1 requires viewing status and deliberately stopping a seeding torrent. |
| Queues and scheduling (`QUEUE-01`) | Manually order waiting downloads, preserve that order across restarts, and admit the next eligible torrent within a two-download limit, including during recovery. Leave active downloads running and deliberately paused torrents stopped when the order changes. Add advanced scheduling and automatic queue priorities. | V1 follows a submitted torrent without prescribing how competing downloads are ordered. |
| Automatic seeding rules (`SEED-02`) | Set ratio and seeding-time targets by tracker. Stop when all enabled targets are met and allow per-torrent overrides. | The owner reads the torrent ratio and chooses when to stop. |
| Torrent and tracker statistics (`STATS-01`) | Show uploaded and downloaded totals, tracker identity, and accumulated seeding time. Group or filter torrents by tracker and show tracker account statistics alongside torrent activity. | The required details are torrent size, torrent ratio, and status. The owner can check an account ratio on its tracker. |
| Resumable file copies (`FILE-04`) | Resume an interrupted private copy on a computer or phone, at home or away, reusing bytes already received. | A complete copy that matches the original meets v1 acceptance. |
| Reuse of existing content (`FILE-03`) | Associate a torrent with complete or partial local files, recheck them, and reuse verified pieces. Fetch only missing or invalid data while respecting stops and queue order. | The v1 workflow starts with a new download. |
| Use by other Home Server services (`FILE-01`) | Let another service read the original downloaded content while it seeds. Each service’s own features belong to its own requirements. | V1 delivers a copy to the owner’s personal device. |
| Workload and shared resources (`SCALE-01`, `RESOURCE-01`) | Support 100 retained torrents and up to two simultaneous downloads while preserving privacy, management access, and recovery. Reduce torrent work under contention to keep other Home Server services responsive. | These targets need a representative shared workload and measurements on the Pi. |
| Bandwidth controls (`BANDWIDTH-01`) | Set separate aggregate upload and download ceilings in the browser and preserve them across restarts. Add scheduled, per-torrent, and per-tracker limits. | The v1 workflow calls for manual management of torrents and leaves bandwidth policy open. |
| Free-space reserve (`STORAGE-01`) | Pause downloads before a configured reserve is consumed, preserve existing content, keep automatic deletion off by default, continue seeding when possible, and tell the owner when to free space. | V1 assumes enough storage for the chosen download. |
| Missing or replaced storage (`STORAGE-02`) | Hold affected transfers if the intended disk is missing at startup or lost during use. Prevent writes to a fallback disk, preserve state, and notify the owner. Resume eligible work when the original returns and require explicit recovery for a replacement. | V1 covers copying and seeding while the intended storage is available. |
| Automatic recovery (`RECOVERY-01`) | After a VPN or storage outage, restart, or power interruption, resume previously running, eligible torrents within five minutes of protection and storage returning. Preserve deliberate stops and alert the owner if recovery fails. | V1 requires traffic to stay blocked throughout a VPN outage. Automatic resumption and its deadline are deferred. |
| Reinstallation and disk loss (`RECOVERY-02`) | Restore the torrent list, queue order, settings, saved torrent files, and seeding state so surviving content can seed again. Recovering all downloaded content after a disk failure would also require a content backup. | V1 covers use of the running Home Server. Recovery of service state and recovery of lost file contents are separate needs. |
| External alerts (`ALERT-01`) | Notify the owner through an external channel about persistent VPN failure, low or missing storage, tracker problems, or failed automatic recovery. Include the action needed. | The owner checks torrent status in the browser in v1. |
| Multiple administrators or collections | Give additional users administrative access or separate torrent collections. | V1 serves one owner. |
