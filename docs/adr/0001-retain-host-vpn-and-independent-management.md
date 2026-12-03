# Retain host VPN enforcement and independent private management

The seedbox will retain the Home Server's existing host-enforced Proton VPN protection and separate Netcup WireGuard management path, adding supervised incoming-peer port allocation and reconciliation. A dedicated torrent VPN container offers existing port-forwarding machinery, but integrating it with the current host-wide VPN would require routing and lifecycle changes while preserving protection for the other Home Server services; retaining the architecture trades that migration for responsibility for the forwarding supervisor.

## Consequences

Seedbox health monitoring and external alert dispatch will run on Netcup through the private management path so that a Pi-side Proton failure cannot block its own notification. This retains a second host as an operational dependency; underlying connectivity and Netcup failures remain distinct from a Pi-side VPN failure and must be covered explicitly by validation and operational guidance.
