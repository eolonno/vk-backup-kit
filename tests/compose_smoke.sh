#!/bin/sh
# Starts compose.yaml on made-up data: from an empty folder to a chat list in the web app, then a
# lost state folder. Needs Docker. Run it from the root of the repository.
set -eu

root="$(pwd)"
work="$(mktemp -d)"
export COMPOSE_PROJECT_NAME=vkbackup-smoke COMPOSE_FILE="$root/compose.yaml"
export IMPORT_DIR="$work/import" BACKUP_DIR="$work/backup" WEB_PORT=18080 OLD_VIEWER_PORT=18081
PUID="$(id -u)" PGID="$(id -g)"
export PUID PGID
site="http://127.0.0.1:$WEB_PORT"

compose() { docker compose --profile old-viewer "$@"; }
finish() {
    code=$?
    [ "$code" = 0 ] || compose logs --no-color
    compose down -v --remove-orphans >/dev/null 2>&1
    rm -rf "$work"
    exit "$code"
}
trap finish EXIT

wait_for() { # command, expected text
    for _ in $(seq 90); do
        if eval "$1" 2>/dev/null | grep -q "$2"; then return 0; fi
        sleep 1
    done
    echo "timeout: $1 never contained $2" >&2
    return 1
}

echo "== an empty start shows the setup page"
docker compose up -d --build web worker
wait_for "curl -fsSL $site/healthz" '"setup"'
wait_for "curl -fsS $site/api/v1/setup" '"waiting"'
curl -fsSL "$site/" | grep -q "Set up your backup"

echo "== an archive in the folder is imported"
python3 - "$work/import/Archive.zip" <<'EOF'
import sys
from pathlib import Path
from tests import fake_export as fx
chats = {n: (f"Chat {n}", [fx.Msg(n, "7:00:00 am on 4 Apr 2022")]) for n in (11, 12, 13)}
fx.build(Path(sys.argv[1]), chats)
EOF
wait_for "curl -fsS $site/healthz" '"ok"'
test "$(curl -fsS "$site/api/v1/chats" | grep -o '"title"' | wc -l)" = 3
curl -fsSL "$site/" | grep -q "Chat 12"

echo "== commands work in the worker, and the catalog is in the storage"
docker compose exec -T worker vkbackup status | grep -q "index"
docker compose exec -T worker sh -c 'ffprobe -version && rclone version && python -c "import yt_dlp"' >/dev/null
test -s "$work/backup/catalog/catalog.sqlite"
test "$(stat -c %u "$work/backup/catalog/catalog.sqlite")" = "$PUID"
wait_for "docker compose ps worker" "(healthy)"

echo "== the old viewer reads the same catalog"
compose up -d viewer
wait_for "curl -fsS http://127.0.0.1:$OLD_VIEWER_PORT/healthz" "ok"

echo "== a lost state comes back from the storage"
rm "$work/import/Archive.zip"
compose down -v
docker compose up -d web worker
wait_for "curl -fsS $site/healthz" '"ok"'
test "$(curl -fsS "$site/api/v1/chats" | grep -o '"title"' | wc -l)" = 3
echo "all good"
