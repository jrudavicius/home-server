#!/bin/sh
set -eu

# A stopped container can restart with the old profile. The previous stack
# sets a fixed container name even when an operator overrides its project.
old_client=$(docker ps -aq --filter "label=com.docker.compose.project=${1:-media}" \
    --filter label=com.docker.compose.service=torrent-client)
names=$(docker ps -a --format '{{.Names}}')
if [ -n "$old_client" ] || printf '%s\n' "$names" | grep -Fxq -- "${2:-media-torrent-client}"; then
    echo "Stop and remove the previous media torrent-client before deploying the Seedbox." >&2
    exit 1
fi
