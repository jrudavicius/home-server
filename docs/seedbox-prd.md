# Seedbox Product Requirements

Status: Agreed requirements; technical-design scope amendments agreed on 2026-12-03.

See the [agreed technical design](seedbox-design.md) for implementation choices, deployment assessment, and verification contracts.

Implementation specification: [GitHub issue #14](https://github.com/jrudavicius/home-server/issues/14).

## Purpose

Provide a personal seedbox on the Raspberry Pi Home Server for secure downloading and continued seeding. The owner belongs to several private trackers and needs to manage seeding and ratios while the Pi also runs other services.

This PRD defines the desired product independently of the current Home Server deployment. It covers user needs, expected behavior, scope, and acceptance criteria. Software selection and configuration, providers, deployment architecture, and notification-service selection belong to technical design.

## Goals and priorities

1. **Protect privacy:** all torrent-related internet traffic requires VPN protection. Privacy takes precedence over uninterrupted transfers.
2. **Support private-tracker participation:** keep torrents seeding indefinitely by default and provide transfer totals, torrent ratios, and tracker information.
3. **Work with limited supervision:** allow management from home or away, recover automatically from interruptions, and notify the owner when attention is needed.
4. **Coexist with other services:** reduce torrent workload during resource contention and preserve existing files when storage is low.
5. **Keep control with the owner:** manual torrent submission and file selection, with deliberate stopping and deletion.

## User and scope

The first release has one administrator: the owner. They use a web interface from a computer or phone to submit and manage torrents and inspect activity. Completed files are available through a supported file-access workflow. Management and file access must be private and authenticated, both at home and remotely.

Selective downloads use uploaded `.torrent` files: the owner adds the torrent paused, chooses which files to download, and then starts it. Private torrents require uploaded `.torrent` files; magnet links are supported for whole-torrent downloads of public torrents. Tracker-specific automatic stopping and display of accumulated seeding time are deferred beyond the first release.

Supported inputs must contain BitTorrent v1 metadata or a v1 magnet identifier; hybrid torrent files may use their v1 representation. Pure BitTorrent v2 inputs and completion that depends solely on an HTTP(S) web seed are outside the first release.

Both private trackers and public torrents are supported, with private-tracker requirements a priority. Completed files are available to the owner's personal devices and other Home Server services while remaining available for seeding.

Submitted `.torrent` files are saved automatically so the owner can retrieve them later for reuse or re-import without a separate save step. These saved metadata files are distinct from the downloaded content and remain available independently of the associated torrent's presence in the active collection.

The Raspberry Pi host, mandatory VPN protection, and computer/phone web access are agreed constraints. Other Home Server services are outside this PRD except for their use of completed files and their need to share resources with the seedbox.

## Intended scale

The first release targets **100 retained torrents and up to two simultaneous downloads**. Retained torrents include those queued, downloading, seeding, or paused under seedbox management.

This is a planning workload to validate against the selected hardware and representative files. It is not a measurement of the current Pi's capacity. Privacy, recovery, and coexistence requirements must hold at this scale.

## Main user journeys

1. **Submit and manage:** the owner uploads a `.torrent` file or pastes a public torrent's magnet link for a whole-torrent download. For a selective download, they upload a `.torrent` file with automatic start disabled, choose the files while it is paused, and then start it. They follow its status and can pause, resume, or remove it from a computer or phone.
2. **Download and seed securely:** downloading proceeds only with VPN protection. Completed torrents continue seeding indefinitely by default, including available content after selected-file completion. The owner deliberately stops torrents when desired; privacy, storage, and resource safeguards still apply.
3. **Use completed files:** the owner retrieves files from home or away and can resume an interrupted retrieval, or another Home Server service consumes them, while preserving their availability for seeding.
4. **Respond to a problem:** when protection or storage becomes unavailable, transfers stop safely. The owner receives actionable alerts when attention is needed. Previously running, eligible torrents resume automatically after the prerequisites return.
5. **Retrieve saved torrent files:** submitting a `.torrent` file automatically saves a copy that the owner can download again for later reuse or re-import. Removing the associated torrent or its downloaded content does not delete the saved `.torrent` copy.
6. **Remove or recover:** removing a torrent keeps its downloaded content by default. Deleting content or a saved `.torrent` copy is an explicit choice. After a reinstall, the owner can recover the torrent list, settings, saved `.torrent` files, and saved seeding state and resume from surviving content.
7. **Reuse existing content:** the owner associates a torrent with complete or partial files already on the intended storage and requests an integrity recheck. Verified content is reused for seeding or completing the selected download without downloading valid data again.

## Product requirements

| ID | Requirement |
| --- | --- |
| PRIV-01 | Downloading and seeding must use a VPN so torrent peers do not see the home's internet IP. |
| PRIV-02 | Transfers must stop when protection is unavailable, with no fallback to an unprotected connection. This applies before protection is established and if protection is lost during operation. |
| PRIV-03 | All torrent-related internet traffic must remain protected, including peer connections, tracker communication, and name lookups, during startup, normal operation, and reconnection. |
| PEER-01 | Allow external torrent peers to initiate connections to the seedbox through the VPN. Incoming peer connectivity must work after startup and be restored after VPN reconnection, including changes to the VPN address or assigned peer port, without exposing the home's internet IP. |
| USER-01 | The first release supports one administrator: the owner. |
| TRACK-01 | Support the owner's private trackers and public torrents. Compatibility with the owner's selected trackers must be validated before release. |
| TRACK-02 | Honor the private flag in torrent metadata: announce only to the torrent's authorized trackers and disable DHT, peer exchange, and local discovery for that torrent. Preserve these controls during startup, normal operation, restart, and reconnection, including when public torrents are active alongside private torrents. Full BEP 27 conformance is outside this release's guarantees. |
| ADD-01 | Accept manually submitted v1-compatible `.torrent` files for private and public torrents, and v1-compatible magnet links for public torrents, through a web interface usable on a computer and phone. The magnet workflow must clearly identify that only public torrents are supported; unsupported formats must produce a clear error. |
| ADD-02 | Support selective downloads through uploaded multi-file `.torrent` files. Allow the owner to add the torrent paused, select which files to download, and then start it, without downloading content before selection. Show selected-file completion separately from completion of the whole torrent and preserve default seeding behavior. File selection before content downloading starts is not required for magnet links in the first release. |
| META-01 | Automatically save submitted `.torrent` metadata files without a separate save step, and allow the owner to retrieve them later through private, authenticated access for reuse or re-import. Preserve a saved copy until the owner explicitly deletes it, independently of removal of the associated torrent or downloaded content. |
| CONTROL-01 | Show torrent status and provide pause, resume, and removal controls. Deliberate pauses must survive interruptions and restarts. |
| QUEUE-01 | Allow the owner to manually order downloads waiting to start. When capacity becomes available, start the next eligible torrent in that order, with no more than two downloads active at once. Reordering does not interrupt active downloads or resume deliberately paused or otherwise explicitly stopped torrents. Preserve queue order across restarts and apply the same concurrency limit during recovery. |
| SEED-01 | Completed torrents continue seeding indefinitely by default until deliberately stopped, subject to privacy, storage, and resource safeguards. The same default applies to available content after selected-file completion, even when the whole torrent remains incomplete. Automatic ratio- and time-based stopping is disabled by default. |
| ACCESS-01 | Allow the owner to manage torrents and retrieve completed files both at home and remotely through private, authenticated access. |
| FILE-01 | Allow completed files to be retrieved by personal devices and used by other Home Server services while preserving the files needed for seeding. |
| FILE-02 | Removing a torrent keeps its downloaded files by default. Deleting its files is a separate, explicit choice that explains the loss of seeding availability and possible effects on other services using those files. |
| FILE-03 | Allow the owner to associate a torrent with existing complete or partial content and request an integrity recheck. Reuse verified content without downloading it again, and download only missing or invalid data needed for the selected files when the torrent is eligible to run. Rechecking must preserve deliberate pauses, explicit stops, and queue eligibility. |
| FILE-04 | Allow interrupted retrieval of a completed file to resume without transferring the entire file again, through a supported workflow on a computer and phone, both at home and remotely. Resumed retrieval must remain private and authenticated and preserve the source file's availability for seeding. |
| RESOURCE-01 | Under resource contention, reduce torrent workload to keep other Home Server services responsive. Torrent throughput yields to those services. |
| BANDWIDTH-01 | Allow the owner to set separate global upload and download limits for torrent data transfers through the web interface. Apply each limit to the aggregate activity of all torrents and preserve the settings across restarts. These are ceilings, not reserved bandwidth; workload must still reduce further when needed to satisfy RESOURCE-01. |
| SCALE-01 | Support the planning workload of 100 retained torrents and up to two simultaneous downloads while meeting privacy, management, recovery, and coexistence requirements. |
| STORAGE-01 | Pause downloads before they consume a configured free-space reserve. Preserve existing files, disable automatic deletion by default, and continue seeding where possible. Tell the owner when space needs to be freed. |
| STORAGE-02 | When the intended storage is absent at startup or becomes unavailable during activity, prevent affected transfers from starting or continuing and prevent fallback writes to other storage. Preserve recoverable torrent state and notify the owner. When the same storage returns, resume eligible activity under RECOVERY-01. Replacement storage requires an explicit recovery process and must not be treated automatically as the returned original storage. |
| RECOVERY-01 | After a VPN or storage outage, restart, or power interruption, resume previously running, eligible torrents within five minutes after VPN protection and required storage are available again. Keep deliberately paused or otherwise explicitly stopped torrents stopped. Alert the owner if automatic recovery fails. |
| RECOVERY-02 | Make the torrent list, queue order, settings, saved `.torrent` files, and saved seeding state recoverable after reinstallation, so activity can resume from surviving content. Downloaded content lost through storage-device failure may be downloaded again; preservation of all downloaded content is outside the first release. |
| STATS-01 | Show each torrent's uploaded and downloaded amounts, torrent ratio, and tracker, with grouping or filtering by tracker. Display of accumulated seeding time is deferred. The owner checks account-wide ratios on tracker websites in the first release. |
| ALERT-01 | Deliver actionable alerts outside the dashboard when attention is needed, including persistent VPN failure, low or unavailable storage, tracker problems, and failed automatic recovery. One external delivery channel is sufficient for the first release; its service is selected during technical design. |

## Success and acceptance criteria

The first release succeeds when the owner can complete the main journeys at the intended scale while satisfying the following criteria. These are release acceptance conditions, not claims about an implementation that has already been tested.

| Scenario | Expected outcome |
| --- | --- |
| Normal protected operation | Downloading and seeding work through the VPN; peers see its address rather than the home's internet IP. Torrent-related tracker communication and name lookups are protected as well. |
| Incoming peer connectivity | An external peer can initiate a connection and exchange torrent data through the VPN after startup and after reconnection. Repeat with a changed VPN address or assigned peer port; incoming connectivity is restored and the home's internet IP remains unexposed. |
| Protection unavailable at startup or lost during activity | No torrent-related internet traffic falls back to the unprotected connection. The same condition holds during reconnection. |
| Manual use from computer and phone | Through a web interface, the owner can submit a `.torrent` file or a public torrent's magnet link for a whole-torrent download, inspect status, and pause, resume, or remove the torrent. Representative private and public torrents can progress from downloading to seeding; private torrents use uploaded `.torrent` files. |
| Selective downloads | From a computer and phone, the owner uploads a multi-file `.torrent` with automatic start disabled, selects a subset of files while the torrent is paused, and starts it only after selection. No content is downloaded before selection. The selected files complete and become available for use without requiring unselected files to finish. The interface distinguishes selected-file completion from whole-torrent completion; available content continues seeding by default. This scenario does not require a magnet-link workflow. |
| Manual download queue | With two downloads active and several waiting, the owner changes the waiting order from a computer and phone. Active downloads continue; when a slot opens, the next eligible torrent starts in the chosen order. Deliberately paused and otherwise explicitly stopped torrents remain stopped. Queue order survives restart, and normal operation and recovery never exceed two simultaneous downloads. |
| Private-torrent announcements and discovery controls | With private and public torrents active together, verify that private torrents announce only to their authorized trackers and do not use DHT, peer exchange, or local discovery. The same controls hold after restart and VPN reconnection; public torrents can continue using their permitted discovery mechanisms. This does not assert tracker-exclusive provenance for every peer connection. |
| Saving and retrieving torrent files | Submitting a `.torrent` file automatically saves a usable copy without another save action. The owner can retrieve and re-import it later. The saved copy remains available after removal of the associated torrent or downloaded content, and is removed only through an explicit choice to delete the saved copy. Access remains private and authenticated. |
| Default seeding and manual stopping | With automatic stopping disabled, completion, reaching a ratio, or elapsed time does not stop seeding. Whole-torrent and selected-file completion both keep available content seeding while required protection and storage are available. The owner can deliberately stop a torrent, and it remains stopped across restarts and recovery. |
| Home and remote access | The authenticated owner can manage torrents and retrieve files from both locations; unauthenticated access is denied. |
| Use of completed files | Retrieving a file or making it available to another Home Server service preserves its availability for seeding. |
| Resumable file retrieval | Interrupt retrieval of a large completed file, then resume using the supported computer and phone workflows, both at home and remotely. Retrieval continues from previously received data without retransferring the whole file, and the completed copy matches the source. Unauthenticated attempts to start or resume retrieval are denied, and the source remains available for seeding. |
| Removal and deletion | Removing a torrent without explicitly choosing deletion leaves its files intact. Deletion is a separate choice whose effect on seeding and other consumers is explained before it is applied. |
| Rechecking and reusing existing content | From a computer and phone, the owner can associate existing content with a torrent and request a recheck. Complete, valid content can seed without being downloaded again. With partial or damaged content, verified data is retained and only missing or invalid data needed for selected files is downloaded when eligible. Rechecking a deliberately paused or otherwise explicitly stopped torrent does not resume it; queue limits still apply. |
| Storage pressure | Before downloads consume the free-space reserve, they pause and the owner is notified. Existing files remain intact; seeding continues where storage and other prerequisites permit. |
| Intended storage absent at startup | With the intended storage missing, affected transfers do not start, even if the usual storage location is writable on another device. No fallback writes occur, recoverable torrent state is preserved, and the owner receives an actionable alert. |
| Intended storage lost during activity | Disconnect the intended storage while torrents are running. Affected transfers stop safely without fallback writes, recoverable torrent state is preserved, and the owner is notified. Restoring the same storage resumes only previously running, eligible activity under the routine recovery criteria. |
| Replacement storage | Substitute a different storage device at the usual location. Transfers remain stopped until the owner explicitly recovers or reestablishes the required content and state; the replacement is not silently accepted as the original device. |
| Routine interruption and recovery | With a mix of running, deliberately paused, and otherwise explicitly stopped torrents, recovery resumes only previously running, still-eligible torrents within five minutes after protection and required storage return. Failed automatic recovery generates an actionable alert. |
| Reinstallation | The owner can recover the torrent list, queue order, settings, saved `.torrent` files, and saved seeding state and resume using surviving content. Recovery of the saved `.torrent` files is required even though recovery of all downloaded content after storage-device failure is outside scope. |
| Intended scale and shared resources | At 100 retained torrents and up to two simultaneous downloads, privacy, management, and recovery checks pass. Under representative competing workloads, torrent workload reduces and other services meet the agreed responsiveness criteria. |
| Global bandwidth controls | From a computer and phone, the owner can change global upload and download limits independently. With enough active demand, aggregate torrent transfer rates respect each limit over the measurement window established during technical design. Limits survive restart, and competing service workloads can reduce torrent activity further under the shared-resource criteria. |
| Statistics and notifications | Uploaded and downloaded amounts, torrent ratios, and tracker information are available, with grouping or filtering by tracker. Display of accumulated seeding time is not required. Problems requiring attention reach the owner outside the dashboard with the affected function and the action needed. |

Resource and storage parameters, representative competing workloads, and measurable responsiveness thresholds must be established during technical design before release validation. The agreed priority for other services remains fixed.

## Outside the first release

- Full [BEP 27](https://www.bittorrent.org/beps/bep_0027.html) conformance, including tracker-exclusive provenance for every peer connection, exclusive use of one tracker at a time, and disconnecting existing peers when switching trackers. The owner chose to retain Transmission 4.1.3 after the technical assessment found these guarantees unsupported by that version; TRACK-02 defines the included guarantees. See [the scope decision](adr/0003-retain-transmission-with-scoped-private-guarantees.md).
- Private-torrent submission through magnet links. The client cannot read a torrent's private flag until its metadata has arrived, so the first release requires `.torrent` uploads for private torrents rather than promising private discovery controls before metadata acquisition.
- Pure BitTorrent v2 torrent files and magnets. The selected client requires a v1 representation; hybrid torrent files remain supported through that representation.
- Completion and automatic recovery when an HTTP(S) web seed is the only content source. Transmission 4.1.3 has a [known stalled-transfer defect under bandwidth limiting](https://github.com/transmission/transmission/pull/9146). Ordinary BitTorrent peer downloads and aggregate bandwidth limits remain in scope, including the limits on any incidental webseed traffic.
- Tracker-specific automatic stopping (deferred SEED-02): optional ratio and seeding-time targets for each tracker, with automatic stopping only after all enabled targets are met and explicit per-torrent overrides taking precedence over tracker defaults.
- Display of accumulated seeding time alongside torrent ratios and transfer totals.
- File selection before content downloading starts for magnet links; selective downloads use `.torrent` uploads.
- Automatic torrent discovery and submission from configured feeds. Selection rules and automation behavior remain for a future release.
- Advanced download scheduling and automatic queue-priority rules; basic manual queue ordering is included.
- Scheduled, per-torrent, and per-tracker bandwidth limits; global upload and download limits are included.
- Integrated tracker-account statistics alongside torrent activity.
- Multiple seedbox administrators or independent per-user collections.
- Guaranteed recovery of all downloaded content following storage-device failure. Saved `.torrent` files are part of the recoverable seedbox state.
- Defining the rest of the Home Server's services beyond shared-resource and file-use requirements.

## Technical design follow-up

The following decisions were resolved in the [agreed technical design](seedbox-design.md). Their implementation and release validation remain pending:

- Select torrent software and configuration, validating computer/phone web management, the `.torrent` selective-download workflow, persistent queue order, and the two-download limit.
- Select a VPN provider supporting incoming peer connectivity, private-access mechanism, deployment architecture, and notification-service integration.
- Choose how to maintain and verify incoming peer connectivity when the VPN address or assigned peer port changes.
- Choose the private, authenticated file-retrieval mechanism and document supported computer and phone workflows for resuming interrupted retrieval.
- Validate the selected software against the owner's private trackers and document the manual seeding workflow needed to follow their rules.
- Choose how to save and retrieve `.torrent` copies independently of the torrent client's managed collection, preserving them after torrent or content removal.
- Size storage, set the free-space reserve and resource budgets, and define representative coexistence benchmarks.
- Define default global bandwidth limits and the measurement window for validating aggregate transfer rates.
- Choose how to verify VPN protection, preserve and restore saved state, identify the intended storage, prevent fallback writes, and recover onto replacement storage.
- Configure notification delivery, persistence thresholds, and repeat behavior.

The current Home Server implementation informed the technical assessment; it does not define these requirements. The design records which parts can be reused and which guarantees still need validation.

## Terminology

Use the definitions in [the project glossary](../GLOSSARY.md), including the distinction between a torrent ratio and a tracker account ratio.
