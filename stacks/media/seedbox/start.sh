#!/bin/sh
set -eu

# LinuxServer disables authentication when either credential is empty.
if [ -z "${USER:-}" ] || [ -z "$(cat "${FILE__PASS:?}")" ]; then
    echo "Seedbox requires an owner username and a nonempty password file" >&2
    exit 1
fi

# The image's fresh settings bind RPC to [::], including on hosts with the
# IPv6 module loaded but disabled for the container. Traefik connects over IPv4.
settings=/config/settings.json
source_settings="$settings"
if [ ! -f "$source_settings" ]; then
    source_settings=/defaults/settings.json
fi
staged=$(mktemp /config/.seedbox-settings.XXXXXX)
trap 'rm -f "$staged"' EXIT
jq '.["rpc-bind-address"] = "0.0.0.0"' "$source_settings" > "$staged"
mv "$staged" "$settings"

exec /init "$@"
