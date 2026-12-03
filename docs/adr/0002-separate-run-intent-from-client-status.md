# Preserve owner run intent separately from client status

The seedbox will retain Transmission 4.1.3, which the owner reports is permitted by a required private tracker, while routing supported owner mutations through a focused control service that durably records run intent and waiting order. Transmission can stop after a storage write error using the same saved running flag as an explicit owner stop, and its normal state writes do not guarantee that each acknowledged command survives immediate power loss. A status-polling supervisor also cannot distinguish an owner stopping an already safeguard-stopped torrent from continued permission to recover it, so the separate intent record and command boundary trade additional integration code for reliable recovery without changing the torrent engine.

## Consequences

The service coordinates safeguard holds and recovery, enforces the two-download limit, and supports targeted changes to the existing web interface.

The native client remains responsible for BitTorrent transfers, content verification, statistics, and resume data. Direct mutation paths that bypass the control service are outside the supported owner workflow; its safety decisions must also remain effective through restart and deployment.
