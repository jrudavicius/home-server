# Seedbox Product Requirements

Status: V1 scope confirmed on 2026-12-05. Deployment validation is pending. Ready for review in [GitHub PR #18](https://github.com/jrudavicius/home-server/pull/18).

Started: 2026-12-05 for this v1 revision, from `main` at `9fe9f7d`. Last updated: 2026-12-05.

## Purpose

Give the owner a place to download files and keep seeding them on the Raspberry Pi Home Server. The owner can take a copy of the downloaded content and use it on a personal device while the Home Server continues seeding the original.

Implementation work for these requirements is tracked in [issue #14](https://github.com/jrudavicius/home-server/issues/14).

For terms such as *torrent file*, *downloaded content*, and *torrent ratio*, see the [project glossary](../GLOSSARY.md).

## Confirmed product scope

V1 serves one owner. Transmission is the selected torrent client. The owner uses its built-in web interface and supported configuration to add a `.torrent` file from any tracker and follow it from downloading to seeding.

| Workflow | On the home network | Away from home |
| --- | --- | --- |
| Manage torrents | Sign in to Transmission from any device with a browser. | Connect to the owner’s private network, then sign in to the same web interface. |
| Copy completed files | Use private, authenticated file access to copy downloaded content to a personal device. | Connect to the private network and use the same file-access workflow. |

The VPN protects the Home Server’s torrent traffic in both cases. If VPN protection is unavailable, torrent traffic stays blocked until protection returns.

## Product requirements

| ID | Requirement |
| --- | --- |
| ACCESS-01 | Let the owner sign in to Transmission’s web interface from any device with a browser. Allow access on the home network. From outside the home, require a connection to the owner’s private network before sign-in. |
| ADD-01 | Accept a manually uploaded `.torrent` file from any tracker. Let the owner inspect its size, torrent ratio, status, and other details in Transmission’s default view for that torrent. |
| FILE-01 | When a download finishes, keep seeding the original until the owner stops the torrent. Let the owner copy the completed files to a personal device through private, authenticated file access at home or away while seeding continues. |
| PRIV-01 | Send all torrent traffic through the VPN, including peer traffic, tracker requests, and torrent-related DNS lookups. Block that traffic whenever VPN protection is unavailable. |

## Success and acceptance criteria

Use a torrent with an available seed so the download can complete. The scenarios below define what to verify on the Home Server during implementation.

| ID | Requirement | Scenario and pass condition |
| --- | --- | --- |
| AC-ACCESS-01 | ACCESS-01 | Sign in from a browser on the home network and open the torrent list. Repeat from outside the home over the private network. Both paths require authentication. Disconnect from the private network while still away and verify that the sign-in page is unreachable. |
| AC-ADD-01 | ADD-01 | Upload a `.torrent` file from a tracker the owner chooses and start the download. Open the torrent’s default view and read its size and torrent ratio. Its status shows when it is downloading and when it begins seeding. |
| AC-FILE-01 | FILE-01 | On the home network, authenticate to file access and copy a completed file to a personal device. Repeat from outside the home over the private network. Both copies match the original, and Transmission still shows the torrent seeding. Stop the torrent and confirm that seeding stops. |
| AC-PRIV-01 | PRIV-01 | During a transfer, verify that peer traffic, tracker requests, and torrent-related DNS lookups use the VPN. Start Transmission with the VPN unavailable, then separately interrupt the VPN during a transfer. In both cases, torrent traffic stays blocked until protection returns. |

## Future features and deferred needs

The earlier PRD records additional needs that can be revisited after v1. [Earlier Seedbox PRD](https://github.com/jrudavicius/home-server/blob/9fe9f7df407035e0320b8621f3fc01b34faeb764/docs/seedbox-prd.md)

| Need | Intended outcome | Why outside v1 |
| --- | --- | --- |
| Additional submission options | Add a magnet link or select individual files before a download starts. | A manual `.torrent` upload covers the agreed submission workflow. |
| Automatic seeding rules | Stop seeding at a chosen ratio or after a chosen duration. | The owner can read the torrent ratio and decide when to stop. |
| External alerts | Hear about a transfer or storage problem while away from Transmission. | The built-in status view covers v1 monitoring. |
| Recovery after reinstallation | Restore torrent state and resume seeding surviving content. | V1 covers using and seeding files on the running Home Server. |
