# Seedbox v1

The owner uses Transmission on the Raspberry Pi Home Server to download files,
copy them to a personal device, and keep seeding from the Pi. V1 uses
Transmission’s built-in web interface and supported configuration.

## Acceptance checks

1. **Sign in from any device.** Open Transmission in a browser on the home
   network and sign in. Away from home, the same sign-in is reachable only
   through the owner’s private network.
2. **Add and inspect a torrent.** Upload a `.torrent` file from any tracker.
   Use Transmission’s default view for that torrent to see its size, torrent
   ratio, status, and other built-in details.
3. **Copy the files and keep seeding.** When the download finishes, copy the
   downloaded content to a personal device through private, authenticated file
   access at home or away. Transmission keeps seeding the originals until the
   owner stops the torrent.
4. **Keep torrent traffic on the VPN.** Peer traffic, tracker requests, and
   torrent-related DNS lookups use only the VPN. If the VPN is unavailable at
   startup or drops during a transfer, torrent traffic stays blocked until
   protection returns.
