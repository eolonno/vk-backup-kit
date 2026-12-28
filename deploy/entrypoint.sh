#!/bin/sh
# Optionally fetches the catalog from an rclone remote, then runs vkbackup.
set -eu

# Older versions of compose.yaml read this file, and some people mounted their own over it. Without
# it, a setting such as `index_text = false` would be lost without a word.
old=/etc/vkbackup/vkbackup.toml
shipped=/usr/local/share/vkbackup/container.toml
if [ "${VKBACKUP_CONFIG:-$old}" != "$old" ] && [ -f "$old" ] && [ -f "$shipped" ] &&
    ! cmp -s "$old" "$shipped"; then
    echo "your settings file is mounted at $old, which is not used any more;" \
        "copy it to config/vkbackup.toml and remove the mount. For a copy of the catalog in the" \
        "storage, as before, add upload = true under [publish]" >&2
    exit 3
fi

if [ "${1:-}" = "serve" ] && [ -n "${VKBACKUP_CATALOG_REMOTE:-}" ]; then
    target="${VKBACKUP_STATE_DIR:-/data}/catalog.sqlite"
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

exec vkbackup "$@"
