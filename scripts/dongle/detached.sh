#!/bin/sh
# Run one of the scripts here so that it finishes even if the SSH connection drops, for example
# because the PC goes to sleep. Stopping halfway through a package install would break apt.
#   sudo sh detached.sh SCRIPT [ARGUMENTS]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
script=$1
shift
exec 9>/run/openstick-setup.lock
flock -n 9 || { echo "[-] A setup or reset is still running on the dongle. Try again in a few minutes." >&2; exit 1; }

log=/var/log/openstick-screen.log
(umask 077; : > "$log")
exec 3<&0
setsid sh "$here/$script" "$@" <&3 >>"$log" 2>&1 &
worker=$!
exec 3<&-
tail -n +1 -s 0.2 -f --pid="$worker" "$log" &
screen=$!
code=0
wait "$worker" || code=$?
wait "$screen" || true
exit "$code"
