#!/bin/bash
# Installs both rooms from this checkout and tries to break them. Changes the
# computer it runs on, so only for a throwaway one (.github/workflows/linux.yml).
set -euo pipefail
cd "$(dirname "$0")/../.."
fail() { echo "FAIL  $1"; sudo journalctl -n 40 --no-pager -o cat -u avcontrol@auditorium -u avcontrol@kids || true; exit 1; }
ok() { echo "PASS  $1"; }
code() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$1" || true; }
wait_for() { for _ in $(seq 1 60); do [ "$(code "$1")" = 200 ] && return 0; sleep 0.5; done; return 1; }
K=http://127.0.0.1:8081 A=http://127.0.0.1:8080

sudo python3 -I linux/avcontrol.py install --from .
cat > /tmp/answers.json <<'J'
{"timezone": "America/Chicago", "rooms": {
 "auditorium": {"AVCONTROL_PIN": "2468", "PCO_CLIENT_ID": "test-client", "PCO_PAT": "test-secret", "COMPANION_HOST": "127.0.0.1", "REAPER_HOST": ""},
 "kids": {"AVCONTROL_PIN": "1357", "COMPANION_HOST": "127.0.0.1"}}}
J
sudo avcontrol setup --answers /tmp/answers.json
[ "$(code $A/)" = 200 ] && ok "the Auditorium answers" || fail "the Auditorium answers"
curl -s $K/api/room | grep -q '"title": "Kids Room"' && ok "the Kids Room answers" || fail "the Kids Room answers"
[ "$(code $K/services.html)" = 404 ] && ok "the Kids Room serves nothing of the Auditorium's" || fail "rooms are separate"
[ "$(timedatectl show -p Timezone --value)" = America/Chicago ] && ok "time zone" || fail "time zone"
[ "$(sudo stat -c '%a %U' /etc/avcontrol/auditorium.env)" = "600 root" ] && ok "logins are private" || fail "logins are private"
ps -o user= -C python3 | grep -q avcontrol && ok "runs without root" || fail "runs without root"
for _ in $(seq 1 15); do curl -s $A/api/calls/screens | grep -q '"link": "ok"' && break; sleep 1; done
curl -s $A/api/calls/screens | grep -q '"link": "ok"' && ok "the rooms found each other for calls" || fail "calls link"
for _ in $(seq 1 15); do F="$(avahi-browse -rpt _avcontrol._tcp 2>/dev/null || true)"; grep -q ';8081;' <<<"$F" && grep -q ';8080;' <<<"$F" && break; sleep 1; done
grep -q ';8081;' <<<"$F" && grep -q ';8080;' <<<"$F" && ok "Macs can find both rooms" || { echo "$F"; fail "Macs can find both rooms"; }

for r in auditorium kids; do sudo systemctl kill -s KILL avcontrol@$r; done; sleep 1
wait_for $A/ && wait_for $K/api/room && ok "both come back after a crash" || fail "both come back after a crash"
[ "$(systemctl is-enabled avcontrol@auditorium avcontrol@kids | sort -u)" = enabled ] && ok "both start with the computer" || fail "start with the computer"

PASS="$(curl -s -X POST -H 'X-AVControl: 1' -H 'Content-Type: application/json' -d '{"pin":"1357"}' $K/api/pin | python3 -c 'import json,sys; print(json.load(sys.stdin)["pass"])')"
TOKEN="$(curl -s -X POST -H 'X-AVControl: 1' -H 'Content-Type: application/json' -H "X-AVControl-Pass: $PASS" -d '{}' $K/api/room/unlock | python3 -c 'import json,sys; print(json.load(sys.stdin)["token"])')"
OLD="$(systemctl show -p MainPID --value avcontrol@kids)"
curl -s -X POST -H 'X-AVControl: 1' -H 'Content-Type: application/json' -H "X-AVControl-Admin: $TOKEN" -d '{}' $K/api/room/admin/restart >/dev/null; sleep 4
wait_for $K/api/room && [ "$(systemctl show -p MainPID --value avcontrol@kids)" != "$OLD" ] && ok "the Restart button works" || fail "the Restart button works"

# A room's data from its Mac
T="$(mktemp -d)"; mkdir "$T/data"; echo '{"room": "kids", "welcomeTitle": "It'"'"'s Sunday"}' > "$T/settings.json"
echo '{"mixer": "demo", "contact": "Pat, 555-0100"}' > "$T/data/kids_room.json"; tar -czf /tmp/kids.tgz -C "$T" settings.json data
sudo avcontrol import /tmp/kids.tgz
curl -s $K/api/room | grep -q 'Pat, 555-0100' && ok "import brings the settings" || fail "import"
sudo grep -q "AVCONTROL_PIN='1357'" /etc/avcontrol/kids.env && ok "import keeps the PIN" || fail "import keeps the PIN"

# A version that doesn't start
B="$(mktemp -d)"; cp -r ./*.py ./*.html ./*.js ./*.css linux "$B/"; echo 9.9.9 > "$B/VERSION"; echo 'raise SystemExit("broken")' > "$B/server.py"
if sudo avcontrol install --from "$B"; then fail "a broken version is refused"; fi
wait_for $A/ && wait_for $K/api/room && avcontrol status | grep -q "Control Server $(cat VERSION)" && ok "a broken version goes back to the old one" || fail "rollback"
echo 9.9.10 > "$B/VERSION"; cp server.py "$B/"
sudo avcontrol install --from "$B"; avcontrol status | grep -q "Control Server 9.9.10" && curl -s $K/api/room | grep -q 'Pat, 555' && ok "a good version installs and keeps the data" || fail "update"
[ "$(ls /opt/avcontrol/versions | wc -l)" -le 2 ] && ok "old versions are cleared away" || fail "old versions"

# Down to one room
python3 - <<'P'
import json; a = json.load(open("/tmp/answers.json")); del a["rooms"]["auditorium"]; json.dump(a, open("/tmp/one.json", "w"))
P
sudo avcontrol setup --answers /tmp/one.json; sleep 1
[ "$(code $A/)" = 000 ] && [ "$(code $K/api/room)" = 200 ] && ok "a room can be turned off" || fail "a room can be turned off"
sudo journalctl --no-pager -o cat -u avcontrol@auditorium -u avcontrol@kids | grep -A12 Traceback && fail "no errors in the logs" || ok "no errors in the logs"
