# Home Server

The Home Server hosts several capabilities on a shared Raspberry Pi. This glossary defines the terms agreed during product discovery and technical design.

## Language

**Home Server**:
The Raspberry Pi device that hosts the seedbox and other services.
_Avoid_: Seedbox, when referring to the entire device.

**Seedbox**:
The Home Server capability for downloading and seeding files using the BitTorrent peer-to-peer protocol.
_Avoid_: Home Server, when referring only to this capability.

**Retained torrent**:
A torrent kept under seedbox management, whether queued, downloading, seeding, or paused. Keeping its downloaded content or a saved torrent file after removal does not make it a retained torrent.

**Torrent file**:
A `.torrent` metadata file used to add or re-import a torrent.
_Avoid_: Downloaded content.

**Saved torrent file**:
A **Torrent file** kept for later retrieval or re-import independently of the associated **Retained torrent** and **Downloaded content**. Removing either does not remove this copy; the **Owner** deletes it separately.

**Downloaded content**:
The files transferred by a torrent for the owner to use or seed.
_Avoid_: Torrent file, when referring to downloaded content.

**Selected-file completion**:
The state in which all files the owner chose to download from a torrent are complete. Other files in that torrent may remain incomplete.
_Avoid_: Whole-torrent completion, when only the selected files are complete.

**Owner**:
The person who administers the seedbox, including its torrents and settings. The first version has one owner.

**Run intent**:
The **Owner**'s choice to allow a **Retained torrent** to run or to keep it deliberately stopped. Permission to run remains subject to queue eligibility and **Safeguard holds**.

**Safeguard hold**:
A temporary restriction on a **Retained torrent** because a protection, storage, or shared-resource prerequisite is not met. It does not change the torrent's **Run intent**.

**Seeding policy**:
The owner's rules for when a completed torrent should continue or stop seeding. A policy can apply to a particular tracker.

**Torrent ratio**:
The torrent client's reported upload-to-download ratio for an individual torrent.
_Avoid_: Account ratio.

**Account ratio**:
The account-wide ratio reported by a tracker for the owner's account on that tracker.
_Avoid_: Torrent ratio.
