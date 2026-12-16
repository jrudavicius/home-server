# Home Server

This glossary defines the Home Server and the capabilities discussed during product discovery.

## Language

**Home Server**:
The shared host for **personal services** and **platform services**.
_Avoid_: Seedbox, when referring to the entire device.

**Personal service**:
A **Home Server** capability that someone uses for a personal activity, such as storing files or seeding torrents.
_Avoid_: Consumer service, day-to-day service.

**Platform service**:
A capability that an operator or another service relies on to run, connect, protect, or recover the **Home Server** and its services.
_Avoid_: Infrastructure service, when naming this category.

**Seedbox**:
The **personal service** for downloading and seeding files using the BitTorrent peer-to-peer protocol.
_Avoid_: Home Server, when referring only to this capability.

**Torrent client**:
The application within the **Seedbox** that manages torrent transfers and seeding.
_Avoid_: A product name when referring to this role generally.

**Personal Drive**:
The **personal service** for storing and accessing personal documents and arbitrary files across the user's devices.
_Avoid_: Home Server, when referring only to this capability; specialized photo, audiobook, or streaming services.

**Active files**:
The current files in the **Personal Drive** collection, excluding retained deleted files and earlier file versions.
_Avoid_: Total storage usage, which also includes recovery data and service overhead.

**Retained torrent**:
A torrent kept under seedbox management, whether queued, downloading, seeding, or paused. Keeping its downloaded content or a saved torrent file after removal does not make it a retained torrent.

**Torrent file**:
A `.torrent` metadata file used to add or re-import a torrent.
_Avoid_: Downloaded content.

**Downloaded content**:
The files transferred by a torrent for the owner to use or seed.
_Avoid_: Torrent file, when referring to downloaded content.

**Selected-file completion**:
The state in which all files the owner chose to download from a torrent are complete. Other files in that torrent may remain incomplete.
_Avoid_: Whole-torrent completion, when only the selected files are complete.

**Owner**:
The person who administers the seedbox, including its torrents and settings. The first version has one owner.

**Seeding policy**:
The owner's rules for when a completed torrent should continue or stop seeding. A policy can apply to a particular tracker.

**Torrent ratio**:
The ratio reported by the torrent client for an individual torrent, using that client's own calculation.
_Avoid_: Account ratio.

**Account ratio**:
The account-wide ratio reported by a tracker for the owner's account on that tracker.
_Avoid_: Torrent ratio.
