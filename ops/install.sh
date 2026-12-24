#!/bin/sh
# Install or update the console on this Mac: copy the built jar out of target/ (a rebuild must never replace the jar
# a running JVM reads), install the LaunchAgent and (re)start it. Run ./build.sh first.
set -e
cd "$(dirname "$0")/.."
H="$HOME/.ramsey-console"
mkdir -p "$H/app"
cp target/ramsey-console-0.1.0.jar "$H/app/ramsey-console.jar.new"
mv "$H/app/ramsey-console.jar.new" "$H/app/ramsey-console.jar"
# the service runs an installed copy of the collector, so editing collector/ in the repo changes nothing live until
# the next install (12-21: a repo edit went live mid-review with the old frontend and mislabelled 72 families)
mkdir -p "$H/app/collector"
cp collector/collect.py "$H/app/collector/collect.py.new"
mv "$H/app/collector/collect.py.new" "$H/app/collector/collect.py"
[ -f "$H/ingest.token" ] || { (umask 077; openssl rand -hex 24 > "$H/ingest.token"); echo "created $H/ingest.token"; }
# machine-specific settings (Java, Python, the M1's ssh host and tree folder, the scratch volume) live in ops/local.env, not in git
[ -f ops/local.env ] && . ./ops/local.env
JAVA=${JAVA:-/opt/homebrew/opt/openjdk/bin/java}
PYTHON=${PYTHON:-/usr/bin/python3}
P="$HOME/Library/LaunchAgents/com.setminusx.ramsey-console.plist"
sed -e "s|@JAVA@|$JAVA|g" -e "s|@PYTHON@|$PYTHON|g" -e "s|@HOME@|$HOME|g" -e "s|@REPO@|$PWD|g" \
    -e "s|@M1_HOST@|${M1_HOST:-}|g" -e "s|@M1_TREES@|${M1_TREES:-}|g" -e "s|@SCRATCH@|${SCRATCH:-}|g" ops/com.setminusx.ramsey-console.plist.in > "$P.new"
plutil -lint "$P.new" >/dev/null
mv "$P.new" "$P"
launchctl bootout "gui/$(id -u)/com.setminusx.ramsey-console" 2>/dev/null || true
# bootout returns before the old JVM has exited; bootstrapping too early fails with "5: Input/output error"
for i in $(seq 1 30); do launchctl print "gui/$(id -u)/com.setminusx.ramsey-console" >/dev/null 2>&1 || break; sleep 1; done
launchctl bootstrap "gui/$(id -u)" "$P"
echo "started; health:"
for i in 1 2 3 4 5 6 7 8 9 10; do sleep 2; curl -sf http://127.0.0.1:36010/api/health && break; done; echo
