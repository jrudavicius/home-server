# Seedbox v1 Technical Notes

The [Seedbox PRD](seedbox-prd.md) defines the four v1 requirements and their acceptance scenarios. Deployment validation is pending.

## Selected torrent client

The owner selected Transmission and its built-in web interface. Use the standard upload dialog to add a `.torrent` file and the default per-torrent view to inspect its size, torrent ratio, status, and other available details. Use Transmission’s supported seeding settings to keep completed content seeding until the owner stops the torrent.
