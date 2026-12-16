# First install of private DNS on the Pi

Complete the [host guard and private routes](../../host/portable/README.md#safe-installation-order)
first. Check `ip -4 address`, `ip -4 route get 10.2.0.1` (via `wg-proton`) and
`sudo ss -luntp 'sport = :53'`. Stop if another resolver owns either private
address on TCP or UDP 53. If the private unit already exists, use the
[upgrade instructions](README.md#dns-and-deployment) instead.

Install `dnsmasq-base` for the binary without enabling a second system service.
Create the directory with `sudo install -d -m 0755 /etc/seedbox-private-dns`.
Use root-owned files. Substitute the current LAN address, subnet and interface
and the enrolled Mac and iPhone peer addresses for the examples below.
Update these settings, the hosts file and the HTTPS binding together after a move.

## Listener and firewall

Save this as `/etc/seedbox-private-dns/dnsmasq.conf`. Keep the [two hosts
rows](README.md#dns-and-deployment) readable by dnsmasq. With
[`localise-queries`](https://thekelleys.org.uk/dnsmasq/docs/dnsmasq-man.html),
the receiving interface selects the matching IPv4 answer.

```ini
bind-dynamic
listen-address=192.168.9.8,10.77.77.2
localise-queries
no-hosts
addn-hosts=/etc/seedbox-private-dns/hosts
local=/home.arpa/
local=/homewherever.duckdns.org/
no-resolv
server=10.2.0.1
```

Save the following as `/etc/seedbox-private-dns/input.nft`. It restricts
requests to the two listener addresses. Reserve this table for the resolver.
The unit replaces only this table on startup, preserving Docker and the VPN
guard. Keep the existing Netcup gateway forwarding limited to enrolled peers.

```nft
table ip seedbox_private_dns
delete table ip seedbox_private_dns
table ip seedbox_private_dns {
    chain input {
        type filter hook input priority -5; policy accept;
        ip daddr { 192.168.9.8, 10.77.77.2 } meta l4proto { tcp, udp } th dport 53 jump clients
    }
    chain clients {
        iifname "wlan0" ip saddr 192.168.9.0/24 ip daddr 192.168.9.8 accept
        iifname "wg-netcup" ip saddr { 10.77.77.3, 10.77.77.4 } ip daddr 10.77.77.2 accept
        drop
    }
}
```

Save `/etc/systemd/system/seedbox-private-dns.service` with these contents.

```systemd
[Unit]
Description=Private Home Server DNS
Requires=home-server-network.service
After=home-server-network.service network-online.target
Wants=network-online.target

[Service]
ExecStartPre=/usr/sbin/nft -f /etc/seedbox-private-dns/input.nft
ExecStart=/usr/sbin/dnsmasq --keep-in-foreground --conf-file=/etc/seedbox-private-dns/dnsmasq.conf
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Run `sudo nft --check -f /etc/seedbox-private-dns/input.nft`,
`sudo systemd-analyze verify /etc/systemd/system/seedbox-private-dns.service`
and `sudo systemctl daemon-reload`. Return to [DNS and deployment](README.md#dns-and-deployment)
to populate the hosts file, test the configuration and start the service.

## Verify the answers

On the Pi, check `sudo ss -luntp 'sport = :53'` for both private addresses
over TCP and UDP and no wildcard dnsmasq socket. Run the following on the Mac
twice. At home with Netcup off set `resolver` to the Pi's LAN IPv4. Away with
Netcup on set it to `10.77.77.2`. Each A lookup must return **only** the chosen
address. Expect no AAAA addresses. Reject timeouts or server failures.

```sh
for name in homewherever.duckdns.org seedbox.homewherever.duckdns.org mousehole.homewherever.duckdns.org
do
  for transport in +notcp +tcp
  do
    dig @"${resolver:?Set the Pi resolver for this network}" "$name" A "$transport" +noall +comments +answer
    dig @"$resolver" "$name" AAAA "$transport" +noall +comments +answer
  done
done
```

Confirm an ordinary public name resolves through the Pi while Proton is up.
From an independent public resolver verify all three names still have empty
A and AAAA answers. Set the Pi as the sole Wi-Fi DNS server at home and
`DNS = 10.77.77.2` in the owner's Netcup profiles. Check the system resolver
on each device. General DNS now depends on Proton. To undo a fresh install,
restore the previous device DNS settings, disable and stop this service, then
remove only its dedicated table with `sudo nft delete table ip seedbox_private_dns`.
