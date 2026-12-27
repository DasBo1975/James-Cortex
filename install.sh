#!/bin/bash
set -euo pipefail
umask 077
cd "$(dirname "$0")"
test "$(id -u)" = 0
. /etc/os-release
test "$ID" = debian && test "$VERSION_ID" = 13 || exit 1
export DEBIAN_FRONTEND=noninteractive
if ! dpkg-query -W -f='${db:Status-Status}\n' python3-psycopg python3 openssl ca-certificates curl python3-websockets | grep -cx installed | grep -qx 6; then
  apt-get update
  apt-get install -y --no-install-recommends python3 python3-psycopg openssl ca-certificates curl python3-websockets
fi
root=/opt/james-core
etc=/etc/james-core
data=/var/lib/james-core
service=james-core.service
exec 9>/run/james-core-install.lock
flock -n 9 || { echo "Installation läuft / installation in progress"; exit 1; }
export JAMES_INSTALLER=1
if [[ -f PAYLOAD.sha256 ]]; then
 sha256sum --quiet -c PAYLOAD.sha256
 ver=$(sha256sum PAYLOAD.sha256 | cut -c1-40)
else
 ver=$(git rev-parse --verify HEAD)
fi
test ! -e james/site_private.py
if [[ -e "$root" && ! -f "$root/.release" ]]; then echo "Unmanaged installation"; exit 1;fi
fresh=0
old=$(readlink "$root/current" || :)
if [[ -e "$root" ]]; then
 [[ "$old" =~ ^/opt/james-core/[a-f0-9]{40}$ && -f "$old/manage.sh" && -s "$data/accounts.sqlite" ]] || { echo "Restore required / Wiederherstellung erforderlich"; exit 1; }
 if [[ "$old" = "$root/$ver" ]]; then
  if [[ -f PAYLOAD.sha256 ]]; then (cd "$old"; sha256sum --quiet -c PAYLOAD.sha256); fi
  echo "Bereits installiert / Already installed https://$(cat "$etc/address"):8443/"
  exit 0
 fi
fi
if [[ ! -e "$root" ]]; then
 address=$(python3 - "${JAMES_ADDRESS:-}" <<'PY'
import ipaddress,socket,subprocess,sys
def fail(message):
    sys.exit(message)
def usable(raw):
    a=ipaddress.ip_address(raw)
    return a.version==4 and not (a.is_loopback or a.is_link_local or a.is_unspecified or a.is_multicast)
ips=[a for a in subprocess.check_output(['hostname','-I'],text=True).split() if usable(a)]
address=sys.argv[1] or (ips[0] if len(ips)==1 else '')
if address not in ips:
    fail('LAN-Adresse wählen / select LAN address: export JAMES_ADDRESS=<IPv4>   '+', '.join(ips))
with socket.socket() as test:
    test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    try:
        test.bind((address,8443))
        test.listen()
    except OSError as exc:
        fail(f'{address}:8443 nicht verfügbar / unavailable ({exc}). Portbelegung prüfen / check port: ss -ltnp')
print(address)
PY
)
 for f in "$etc" "$data" /etc/systemd/system/$service; do test ! -e "$f" || exit 1; done
 if id james-core >/dev/null 2>&1; then exit 1;fi
 useradd --system --home-dir "$data" --shell /usr/sbin/nologin --user-group james-core
 install -d -m 755 "$root"
 touch "$root/.release"
 install -d -o james-core -g james-core -m 700 "$data"
 install -d -g james-core -m 750 "$etc"
 echo "$address" > "$etc/address"
 fresh=1
 openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 90 -subj "/CN=$address" -addext "subjectAltName=IP:$address" -addext "extendedKeyUsage=serverAuth" -keyout "$etc/server.key" -out "$etc/server.crt"
 chgrp james-core "$etc"/*
 chmod 640 "$etc"/*
fi
if [[ "$fresh" = 0 && ! -f "$data/accounts.sqlite" ]]; then
 echo 'Missing account database. Legacy installation or damaged state. Restore before updating.'
 exit 1
fi
if [[ "$fresh" = 0 ]];then
 runuser -u james-core -- python3 -B -c "import sqlite3; c=sqlite3.connect('file:$data/accounts.sqlite?mode=ro',uri=True); ok=c.execute('PRAGMA integrity_check').fetchone()==('ok',) and c.execute(\"SELECT 1 FROM users WHERE admin=1 AND status='active'\").fetchone(); raise SystemExit(0 if ok else 'Erst Einrichtung abschließen / Complete setup or restore before updating')"
fi
dest="$root/$ver"
if [[ -e "$dest" ]]; then
 test -f PAYLOAD.sha256 && cmp PAYLOAD.sha256 "$dest/PAYLOAD.sha256" || exit 1
 (cd "$dest"; sha256sum --quiet -c PAYLOAD.sha256)
elif [[ -f PAYLOAD.sha256 ]]; then
 install -d -m 755 "$dest"
 cut -c67- PAYLOAD.sha256 | tar -cf - --verbatim-files-from -T - | tar -xf - -C "$dest"
 cp PAYLOAD.sha256 "$dest/"
 (cd "$dest"; sha256sum --quiet -c PAYLOAD.sha256)
else
 install -d -m 755 "$dest"
 git archive HEAD james install.sh manage.sh james-core.service | tar -xf - -C "$dest"
fi
chmod -R u=rwX,go=rX "$dest"
(cd "$dest"; python3 -B -c "import james.standalone, psycopg")
if [[ "$fresh" = 1 ]];then
 (cd "$dest"; runuser -u james-core -- python3 -B -c 'from james.accounts import initialize;initialize()')
fi
revert(){
 rc=$?
 trap - EXIT
 if [[ -n "$old" ]]; then
  if [[ -n "${snapshot:-}" ]]; then
   bash "$dest/manage.sh" restore "${snapshot##*/}"
  else
   systemctl start "$service"
  fi
 else
  systemctl disable --now "$service" || true
 fi
 exit "$rc"
}
trap revert EXIT
if [[ -n "$old" ]]; then
 snapshot=$(JAMES_HOLD=1 bash "$dest/manage.sh" backup)
 echo "Sicherung / Backup $snapshot"
 (cd "$dest"; runuser -u james-core -- python3 -B -c 'from james.accounts import upgrade;upgrade()')
fi
activate(){
 ln -sfn "$1" "$root/next"
 mv -Tf "$root/next" "$root/current"
 install -m 644 "$1/james-core.service" /etc/systemd/system/$service
 install -m 755 "$1/manage.sh" /usr/local/sbin/james-manage
 systemctl daemon-reload
 systemctl enable "$service"
 systemctl restart "$service"
}
activate "$dest"
url="https://$(cat "$etc/address"):8443/"
if ! curl --noproxy '*' -fs --max-time 5 --retry 8 --retry-all-errors --retry-delay 1 --cacert "$etc/server.crt" "$url" -o /dev/null; then
 echo "HTTPS-Test fehlgeschlagen / failed. journalctl -u james-core"
 exit 1
fi
trap - EXIT
python3 -B -c 'from james import VERSION;print(VERSION)'
printf '\nJAMES CORTEX · %s\n\n  Im Browser öffnen / Open in your browser\n  %s\n\n' "$ver" "$url"
echo 'Vor der Eingabe Fingerabdruck vergleichen / Compare the certificate fingerprint before entering credentials.'
openssl x509 -in "$etc/server.crt" -noout -fingerprint -sha256
if [[ "$fresh" = 1 ]];then
 echo "Erstes Administratorkonto im Browser erstellen / Create your first administrator in the browser."
 echo 'Nur im vertrauenswürdigen LAN. Wer sich zuerst registriert, wird Administrator. Jetzt einrichten!'
 echo 'Trusted LAN only. The first person to register becomes administrator. Set up now!'
fi
