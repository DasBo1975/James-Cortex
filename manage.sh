#!/bin/bash
set -euo pipefail
umask 077
test "$(id -u)" = 0
if [[ "${JAMES_INSTALLER:-}" != 1 ]]; then
 exec 9>/run/james-core-install.lock
 flock -n 9 || exit 1
fi
root=/opt/james-core
store=/var/lib/james-core
backup=/var/backups/james-core
test -f "$root/.release"
install -d -m 700 "$backup"
stamp=$(date +%Y%m%d-%H%M%S)-$$
case "$1" in
backup)
  if [[ -e "$store/setup.json" ]] && ! python3 -I -c 'import json,sys;sys.exit(int(bool(json.load(open(sys.argv[1])).get("pg"))))' "$store/setup.json"; then
    echo "PostgreSQL requires separate server backup before update"; exit 1
  fi
  systemctl stop james-core
  if [[ "${JAMES_HOLD:-}" != 1 ]]; then trap 'systemctl start james-core' EXIT; fi
  file="$backup/$stamp.tar"
  tar -C / -cf "$file" etc/james-core var/lib/james-core
  tar -tf "$file" >/dev/null
  readlink "$root/current" > "$file.version"
  sha256sum "$file" "$file.version" > "$file.sha256"
  echo "$file"
  ;;
restore)
  [[ "$2" =~ ^[0-9]{8}-[0-9]{6}-[0-9]+\.tar$ ]]
  file="$backup/$2"
  sha256sum --check "$file.sha256"
  dest=$(cat "$file.version")
  [[ "$dest" =~ ^/opt/james-core/[a-f0-9]{40}$ ]]
  test -f "$dest/james-core.service"
  systemctl stop james-core
  stage=$(mktemp -d "$backup/restore.XXXXXXXX")
  tar -xf "$file" -C "$stage"
  test -s "$stage/var/lib/james-core/accounts.sqlite"
  test -s "$stage/etc/james-core/server.crt"
  mv "$store" "$stage/previous-data"
  mv /etc/james-core "$stage/previous-etc"
  mv "$stage/var/lib/james-core" "$store"
  mv "$stage/etc/james-core" /etc/james-core
  ln -sfn "$dest" "$root/next"
  mv -Tf "$root/next" "$root/current"
  install -m 644 "$dest/james-core.service" /etc/systemd/system/
  install -m 755 "$dest/manage.sh" /usr/local/sbin/james-manage
  systemctl daemon-reload
  systemctl start james-core
  ;;
*) echo 'james-manage backup | restore FILE.tar';exit 1;;
esac
