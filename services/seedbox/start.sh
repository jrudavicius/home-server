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

# The image's fresh settings bind RPC to [::], including on hosts with the
# IPv6 module loaded but disabled for the container. Traefik connects over IPv4.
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
    "rpc-bind-address": "0.0.0.0",
    "incomplete-dir-enabled": true,
    "incomplete-dir": "/downloads/incomplete",
    "download-dir": "/downloads/complete",
    "ratio-limit-enabled": false,
    "idle-seeding-limit-enabled": false
}' "$source_settings" > "$staged"
mv "$staged" "$settings"

exec /init "$@"
