#!/bin/sh
# Starts compose.yaml on made-up data: from an empty folder to a chat list in the web app, then a
# lost state folder. Needs Docker. Run it from the root of the repository.
#
# It works on a copy of the tracked files and ignores your own .env and variables, so it can never
# touch a real backup.
set -eu

work="$(mktemp -d)"
mkdir "$work/src"
git ls-files -z | xargs -0 cp --parents -t "$work/src"
cd "$work/src"
for name in $(env | grep -oE '^(COMPOSE|VKBACKUP|RCLONE)_[A-Z0-9_]*'); do unset "$name"; done
unset STATE_DIR WEB_BIND
export CONFIG_DIR="$work/config"
export COMPOSE_PROJECT_NAME=vkbackup-smoke VERSION=smoke
export IMPORT_DIR="$work/import" BACKUP_DIR="$work/backup" WEB_PORT=18080 OLD_VIEWER_PORT=18081
PUID="$(id -u)" PGID="$(id -g)"
export PUID PGID
site="http://127.0.0.1:$WEB_PORT"

compose() { docker compose --profile old-viewer "$@"; }
finish() {
    code=$?
    [ "$code" = 0 ] || compose logs --no-color
    compose down -v --remove-orphans >/dev/null 2>&1
    rm -rf "$work" || true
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

echo "== the first start creates the settings file"
test "$(stat -c "%u %a" "$work/config/vkbackup.toml")" = "$PUID 600"
docker compose exec -T worker vkbackup config --changed | grep -q '^publish.upload = true  # file$'
docker compose exec -T web sh -c '! touch /config/x' 2>/dev/null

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
test "$(stat -c "%u %a" "$work/backup/catalog/catalog.sqlite")" = "$PUID 600"
wait_for "docker compose ps worker" "(healthy)"

echo "== the site can change nothing and does not see the state"
docker compose exec -T web sh -c '! touch /published/x && ! touch /backup/x && ! ls /data/catalog.sqlite && ! ls /import' 2>/dev/null

echo "== the worker can write uploads into the import folder"
docker compose exec -T worker sh -c 'touch /import/.probe && rm /import/.probe'

echo "== another user can take over"
PUID=1234 docker compose up -d web worker
wait_for "docker compose exec -T worker id -u" "1234"
docker compose exec -T worker vkbackup status | grep -q "index"
wait_for "curl -fsS $site/healthz" '"ok"'
docker compose up -d web worker
wait_for "docker compose exec -T worker id -u" "^$PUID$"

echo "== the old viewer reads the same catalog"
compose up -d viewer
wait_for "curl -fsS http://127.0.0.1:$OLD_VIEWER_PORT/healthz" "ok"

echo "== a lost state comes back from the storage"
rm "$work/import/Archive.zip"
compose down -v
docker compose up -d web worker
wait_for "curl -fsS $site/healthz" '"ok"'
test "$(curl -fsS "$site/api/v1/chats" | grep -o '"title"' | wc -l)" = 3

echo "== site and worker use the settings file, and a new start keeps it"
sed -i 's/^timezone = .*/timezone = "Asia\/Tbilisi"/' "$work/config/vkbackup.toml"
docker compose up -d --force-recreate web worker
wait_for "curl -fsS $site/healthz" '"ok"'
docker compose logs --no-color web | grep -q '"timezone":"Asia/Tbilisi"'
docker compose exec -T worker vkbackup config --changed | grep -q '^export.timezone = "Asia/Tbilisi"  # file$'

echo "== a file mounted at the old place is not ignored"
code=0
timeout 60 docker compose run --rm --no-deps -v "$work/config/vkbackup.toml:/etc/vkbackup/vkbackup.toml:ro" worker status >"$work/old.log" 2>&1 || code=$?
test "$code" = 3
grep -q "not used any more" "$work/old.log"

echo "== the image of the site works without compose.yaml"
docker run --rm --entrypoint sh ghcr.io/eolonno/vk-backup-kit-web:smoke -c 'cat "$VKBACKUP_CONFIG"' | grep -q '^path = "/backup"$'

echo "== jobs need a page of this site, and run in the worker"
job() { # expected status, origin
    got="$(curl -s -o /dev/null -w '%{http_code}' -H "Origin: $2" --json '{"action":"verify"}' "$site/api/v1/backup/jobs")"
    [ "$got" = "$1" ] || { echo "expected $1, got $got" >&2; return 1; }
}
wait_for "curl -fsS $site/api/v1/backup" '"state":"idle"'
job 403 http://evil.example
job 202 "$site"
wait_for "curl -fsS $site/api/v1/backup" '"action":"verify","result":"done"'

echo "== the schedule of the site is saved in the settings file"
curl -fsS -o /dev/null -H "Origin: $site" --json '{"verify":{"every":"month","on":28,"time":"04:30"}}' "$site/api/v1/backup/schedule"
grep -A 3 '^\[schedule.verify\]$' "$work/config/vkbackup.toml" | grep -q '^time = "04:30"$'
grep -q '^# vk-backup-kit configuration' "$work/config/vkbackup.toml"
test "$(stat -c "%u %a" "$work/config/vkbackup.toml")" = "$PUID 600"
docker compose restart worker
wait_for "curl -fsS $site/api/v1/backup/schedule" '"time":"04:30"'

echo "== an archive can be uploaded through the site"
python3 - "$work/New.zip" <<'EOF'
import os
import sys
import zipfile
from pathlib import Path
from tests import fake_export as fx
chats = {n: (f"Chat {n}", [fx.Msg(n, "7:00:00 am on 4 Apr 2022")]) for n in (11, 12, 13, 14)}
fx.build(Path(sys.argv[1]), chats)
with zipfile.ZipFile(sys.argv[1], "a") as archive:  # larger than the usual limit of the server
    archive.writestr("filler.bin", os.urandom(3_000_000))
EOF
upload() { # expected status, origin
    got="$(curl -s -o /dev/null -w '%{http_code}' -H "Origin: $2" -H 'Content-Type: application/zip' -X POST -T "$work/New.zip" "$site/api/v1/backup/upload")"
    [ "$got" = "$1" ] || { echo "expected $1, got $got" >&2; return 1; }
}
upload 403 http://evil.example
upload 202 "$site"
wait_for "curl -fsS $site/api/v1/chats" "Chat 14"

echo "== a login from an older version is not ignored"
code=0
timeout 60 docker compose run --rm --no-deps -e VKBACKUP_VIEWER_USER=me web >"$work/login.log" 2>&1 || code=$?
if [ "$code" = 0 ] || [ "$code" = 124 ]; then
    echo "the site started with a login that does not exist any more" >&2
    exit 1
fi
grep -q "the login was removed" "$work/login.log"
echo "all good"
