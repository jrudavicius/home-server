#!/bin/sh
set -eu

# A stopped container can be started again with its old profile mounts.
old_client=$(docker ps -aq --filter "label=com.docker.compose.project=${1:-media}" \
    --filter label=com.docker.compose.service=torrent-client)
if [ -n "$old_client" ]; then
    echo "Stop and remove the previous media torrent-client before deploying the Seedbox." >&2
    exit 1
fi
