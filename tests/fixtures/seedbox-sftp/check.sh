#!/usr/bin/env bash
# Runs inside the disposable OpenSSH container with loopback networking.
set -euo pipefail

ssh-keygen -A >/dev/null
for device in mac iphone; do
  ssh-keygen -q -t ed25519 -N '' -f "/tmp/$device"
  install -m 0644 "/tmp/$device.pub" "/etc/ssh/seedbox-files/$device.pub"
done

for route in 'addr=192.168.88.20,laddr=192.168.88.250' 'addr=10.77.77.3,laddr=10.77.77.2'; do
  /usr/sbin/sshd -T -C "user=seedbox-files,host=mac,lport=22,$route" > /tmp/effective
  grep -Fx 'disableforwarding yes' /tmp/effective
  grep -Fx 'authenticationmethods publickey' /tmp/effective
  grep -Fx 'forcecommand internal-sftp -R' /tmp/effective
  grep -Fx 'chrootdirectory /srv/sftp/seedbox' /tmp/effective
done

# Transmission can still write the same file through the original media path.
printf 'complete\n' >> /srv/storage/media/seedbox/complete/content
test "$(cat /srv/sftp/seedbox/complete/content)" = complete
test "$(ls -A /srv/sftp/seedbox)" = complete
grep -Fx partial /srv/storage/media/seedbox/incomplete/partial
if touch /srv/sftp/seedbox/complete/disposable; then
  echo 'The completed bind mount allowed a write.' >&2
  exit 1
fi

/usr/sbin/sshd -p 2222 -o ListenAddress=127.0.0.1
request() {
  local command=$1
  shift
  sftp -q -b - -F /dev/null -P 2222 -o UserKnownHostsFile=/tmp/known_hosts \
    -o StrictHostKeyChecking=accept-new -o IdentityAgent=none -o IdentitiesOnly=yes \
    "$@" seedbox-files@127.0.0.1 <<< "$command"
}
must_deny() {
  if request "$@"; then
    echo "SFTP unexpectedly allowed $1" >&2
    exit 1
  fi
}

for device in mac iphone; do
  request "get /complete/content /tmp/$device.copy" -i "/tmp/$device"
  cmp /srv/storage/media/seedbox/complete/content "/tmp/$device.copy"
done
must_deny 'put /tmp/mac.copy /complete/disposable' -i /tmp/mac
must_deny 'put /tmp/mac.copy /complete/content' -i /tmp/mac
must_deny 'ls /incomplete' -i /tmp/mac
must_deny 'get /incomplete/partial /tmp/partial.copy' -i /tmp/mac
must_deny 'get /complete/content /tmp/unsigned.copy' -o PubkeyAuthentication=no
request 'get /complete/content /tmp/final.copy' -i /tmp/mac
cmp /tmp/final.copy /tmp/mac.copy
echo 'Both device keys copied the original. Writes, incomplete paths, and an unauthenticated read were denied.'
