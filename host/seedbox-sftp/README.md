# Completed downloads over SFTP

The Mac and iPhone sign in to the Pi’s existing SSH service as `seedbox-files`.
The account sees completed downloads under `/complete`. Transmission continues
seeding through its writable download directory. Install this during [Seedbox deployment
and live acceptance](https://github.com/jrudavicius/home-server/issues/28).

## Prepare the account and export

On each device generate a separate SFTP key pair. Copy just the two public keys
to the Pi as `mac.pub` and `iphone.pub`. From the repository root on the Pi,
create a dedicated account with home directory `/` inside the chroot.

```sh
sudo useradd --system --user-group --no-create-home --home-dir / \
  --shell /usr/sbin/nologin --password '*' seedbox-files
sudo install -d -o root -g root -m 0755 /etc/ssh/seedbox-files /srv/sftp/seedbox/complete
sudo install -o root -g root -m 0644 mac.pub iphone.pub /etc/ssh/seedbox-files/
sudo install -o root -g root -m 0644 host/seedbox-sftp/srv-sftp-seedbox-complete.mount /etc/systemd/system/
```

OpenSSH requires root ownership and no group or other write permission on
`/srv`, `/srv/sftp` and `/srv/sftp/seedbox`. Keep just the `complete`
mountpoint inside this chroot. The mount unit checks that `/srv/storage` is a
mount point and exports `/srv/storage/seedbox/complete`. Confirm that
the completed directory exists on the [prepared Seedbox disk](../../services/seedbox/v1-technical-design.md#prepare-the-seedbox-directories)
before starting the mount. If either storage setting differs on your host,
edit the installed unit before enabling it. Set `ConditionPathIsMountPoint=`
to the absolute value of `STORAGE_PATH`, and `What=` and `RequiresMountsFor=`
to the absolute value of `SEEDBOX_PATH` followed by `/complete`.

```sh
sudo systemctl daemon-reload
sudo systemctl enable --now srv-sftp-seedbox-complete.mount
findmnt --mountpoint /srv/sftp/seedbox/complete --output TARGET,SOURCE,VFS-OPTIONS
```

Verify the source and the `ro` mount flag. The file account needs read
permission on completed files and search permission on their directories.
Verify this with a representative download under `/srv/sftp/seedbox/complete`.
If the content needs a read ACL for this account, set the corresponding
default ACL where Transmission creates files. Files moved from the incomplete
directory keep their permissions.

## Enable key-only SFTP

Install the account match early in the Pi's OpenSSH configuration so it takes
precedence over any overlapping address matches. Use the actual Mac LAN and
Netcup connection addresses to check the effective settings before reloading
the existing SSH service. The addresses below are examples.

```sh
sudo install -o root -g root -m 0644 host/seedbox-sftp/00-seedbox-sftp.conf /etc/ssh/sshd_config.d/
sudo /usr/sbin/sshd -t
for route in 'addr=192.168.88.20,laddr=192.168.88.250' 'addr=10.77.77.3,laddr=10.77.77.2'; do
  sudo /usr/sbin/sshd -T -C "user=seedbox-files,host=mac,lport=22,$route" |
    grep -E '^(authenticationmethods|authorizedkeysfile|chrootdirectory|disableforwarding|forcecommand) '
done
```

Both results should show `publickey`, the two device key files,
`/srv/sftp/seedbox`, `disableforwarding yes`, and `internal-sftp -R`.
Keep your current admin session open while running `sudo systemctl reload ssh`.
Connect on port 22 using the Pi’s LAN address at home or `10.77.77.2` over
Netcup when away. Select the corresponding device key and copy from `/complete`.

To revoke a device, remove its public key from `/etc/ssh/seedbox-files/`.
For rollback, revoke both keys and end any existing file-account sessions.
Remove the SFTP drop-in, validate and reload SSH, then disable and stop
`srv-sftp-seedbox-complete.mount`.
