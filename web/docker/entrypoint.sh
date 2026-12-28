#!/bin/sh
# Optionally fetches the catalog from an rclone remote, then starts the server.
set -eu

if [ -n "${VKBACKUP_CATALOG_REMOTE:-}" ]; then
    export VKBACKUP_CATALOG="${VKBACKUP_CATALOG:-/data/catalog.sqlite}"
    target="$VKBACKUP_CATALOG"
    echo "checking for a newer catalog"
    # A download is a new file with another inode. The number of the old one is kept until the
    # end, in case we are stopped halfway.
    inode() { stat -c %i "$target" 2>/dev/null || true; }
    before="$(cat "$target.previous" 2>/dev/null || inode)"
    { echo "$before" >"$target.previous"; } 2>/dev/null || true
    # rclone writes to a temporary name first, so a failed download cannot damage the old file.
    if rclone copyto --update "$VKBACKUP_CATALOG_REMOTE" "$target"; then
        :
    elif [ -f "$target" ]; then
        echo "download failed; using the catalog from last time" >&2
    else
        echo "cannot download the catalog; check VKBACKUP_CATALOG_REMOTE and the remote" >&2
        exit 1
    fi
    # Changes in the old WAL file belong to the old catalog. Without a download they count.
    [ "$before" = "$(inode)" ] || rm -f "$target-wal" "$target-shm"
    rm -f "$target.previous"
fi

exec "$@"
