#!/bin/sh
set -eu

# LinuxServer disables authentication when either credential is empty.
if [ -z "${USER:-}" ] || [ -z "$(cat "${FILE__PASS:?}")" ]; then
    echo "Seedbox requires an owner username and a nonempty password file" >&2
    exit 1
fi

# Prepare missing download directories and preserve existing permissions.
for dir in /downloads/incomplete /downloads/complete; do
    if [ ! -d "$dir" ]; then
        mkdir -p "$dir"
        chown "${PUID:?}:${PGID:?}" "$dir"
    fi
done

# The stock UI and tools reach the guarded gateway on 9091. Only the gateway
# and coordinator share the worker socket. A container start ends any old writer.
install -d -m 0700 -o "$PUID" -g "$PGID" /run/seedbox-rpc
# Publish the same username the image consumes. The worker has read-only
# access to this private volume and reopens the file on every request.
(
    umask 077
    owner=$(mktemp /run/seedbox-rpc/.owner.XXXXXX)
    trap 'rm -f "$owner"' EXIT
    printf '%s' "$USER" > "$owner"
    chmod 0400 "$owner"
    chown "$PUID:$PGID" "$owner"
    mv -f "$owner" /run/seedbox-rpc/owner-username
)
rm -f /run/seedbox-rpc/uncertain-writer
# Register the gateway as an s6 longrun alongside the daemon.
services=/etc/s6-overlay/s6-rc.d
mkdir -p "$services/mam-rpc/dependencies.d"
echo longrun > "$services/mam-rpc/type"
cp /seedbox/mam/rpc-service/run "$services/mam-rpc/run"
touch "$services/mam-rpc/dependencies.d/init-services" "$services/user/contents.d/mam-rpc"

settings=/config/settings.json
source_settings="$settings"
if [ ! -f "$source_settings" ]; then
    source_settings=/defaults/settings.json
fi
staged=$(mktemp /config/.seedbox-settings.XXXXXX)
trap 'rm -f "$staged"' EXIT
jq 'del(.peer_port_random_on_start, .port_forwarding_enabled) + {
    "peer-port-random-on-start": false,
    "port-forwarding-enabled": false,
    "rpc-bind-address": "127.0.0.1",
    "rpc-port": 9092,
    "incomplete-dir-enabled": true,
    "incomplete-dir": "/downloads/incomplete",
    "download-dir": "/downloads/complete",
    "ratio-limit-enabled": false,
    "idle-seeding-limit-enabled": false
}' "$source_settings" > "$staged"
mv "$staged" "$settings"

exec /init "$@"
