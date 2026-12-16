# iPhone browser access

Use `https://homewherever.duckdns.org/` and follow **Seedbox** to
`https://seedbox.homewherever.duckdns.org/`. At home, set the Wi-Fi network’s
DNS to the Pi’s LAN address. Away, connect to Netcup WireGuard. Its DNS
setting sends ordinary lookups to the Pi too. [Private DNS and HTTPS](../../../stacks/entrypoint/README.md)
Enroll the real phone during
the [Seedbox deployment](https://github.com/jrudavicius/home-server/issues/28).

## Choose the address and keys

The examples use `10.77.77.4/32`. Check the gateway's active assignments with
`sudo wg show wg0 allowed-ips`, its saved peers and any reserved addresses.
Choose an unused host address in `10.77.77.0/24`. The gateway, Pi and Mac
already use `.1`, `.2` and `.3`. Substitute the chosen address in every example.

On the iPhone, create a tunnel from scratch in WireGuard. Generate a new key pair
on the phone and copy its public key to the gateway. Enter the interface address
and Netcup peer settings from the [iPhone profile](iphone.conf.example). Use the
gateway's public endpoint and the key from `sudo wg show wg0 public-key`. The
phone routes only `10.77.77.2/32` to this peer. Keep the tunnel off until the
gateway and Pi are ready.

## Netcup

1. Append the [iPhone peer](gateway-peer.conf.example) with its public key and
   assigned `/32` to the existing `/etc/wireguard/wg0.conf`. Leave the Pi and
   Mac peers in place. Reload the running peers with `sudo systemctl reload
   wg-quick@wg0`. Confirm that `wg show wg0 allowed-ips` lists the iPhone's
   own key and `/32`.
2. Keep IPv4 forwarding enabled. In the persistent nftables configuration,
   define `iphone_ipv4` as the selected address (for example
   `define iphone_ipv4 = 10.77.77.4`). Add the two [forwarding rules](forward.nft)
   inside the existing forward chain alongside the Mac rules, before any
   terminal drop. Validate and reload the gateway's existing ruleset. These
   rules accept phone-to-Pi traffic on `wg0` and only established replies from the Pi.

## Pi

For fresh provisioning, supply `--iphone-address 10.77.77.4` with the chosen
address when running [the profile preparation](../README.md#safe-installation-order).
It includes the new address in both the management peer and the guard.

For an existing Pi, use a LAN session to update the installed configuration while
keeping the existing keys.

1. In `/etc/NetworkManager/system-connections/home-server-netcup.nmconnection`,
   append the iPhone's `/32` to `allowed-ips` in the gateway's
   `[wireguard-peer.…]` section. For the example address the result is
   `allowed-ips=10.77.77.1/32;10.77.77.3/32;10.77.77.4/32;`. Keep any
   additional enrolled entries and `peer-routes=true` under `[wireguard]`.
2. Append the bare iPhone address to `management.clients` in
   `/etc/home-server/portable-network.json`. Reload the configuration and check both return routes.

   ```sh
   sudo systemctl reload home-server-network
   sudo nmcli connection load /etc/NetworkManager/system-connections/home-server-netcup.nmconnection
   sudo nmcli connection up home-server-netcup
   sudo wg show wg-netcup allowed-ips
   ip -4 route get 10.77.77.4
   ip -4 route get 10.77.77.3
   sudo nft list set inet home_server_portable management4
   ```

Both route lookups must select `wg-netcup`. The management set must contain
the gateway, Mac and iPhone. To undo enrollment, remove the iPhone entries on
the Pi and gateway, reload those same configurations, and disable the phone tunnel.

## Disposable verification

Run `sudo python3 host/portable/test_iphone_route.py` on Linux with
`wireguard-tools`, `iproute2`, `nftables` and `ping`. The test uses disposable
keys, the prepared Pi profile and guard, the peer examples, and the actual
gateway forwarding rules. All traffic stays inside temporary network namespaces.
