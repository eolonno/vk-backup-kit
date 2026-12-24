#!/bin/sh
# Optionally fetches the catalog from an rclone remote, then runs vkbackup.
set -eu

if [ "${1:-}" = "serve" ] && [ -n "${VKBACKUP_CATALOG_REMOTE:-}" ]; then
    target="${VKBACKUP_STATE_DIR:-/data}/catalog.sqlite"
    echo "checking for a newer catalog"
    version() { stat -c '%i %Y %s' "$target" 2>/dev/null || true; }
    before="$(version)"
    # rclone writes to a temporary name first, so a failed download cannot damage the old file.
    if rclone copyto --update "$VKBACKUP_CATALOG_REMOTE" "$target"; then
        # Changes in the old WAL file belong to the old catalog. Without a download they count.
        [ "$before" = "$(version)" ] || rm -f "$target-wal" "$target-shm"
    elif [ -f "$target" ]; then
        echo "download failed; using the catalog from last time" >&2
    else
        echo "cannot download the catalog; check VKBACKUP_CATALOG_REMOTE and the remote" >&2
        exit 1
    fi
fi

exec vkbackup "$@"
