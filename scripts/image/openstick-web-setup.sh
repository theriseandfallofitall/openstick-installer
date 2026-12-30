#!/bin/sh
# Sets the stick up with the answers given on the web flasher. The page writes them to a part of the
# storage that no partition uses. Runs on the dongle as root at every start, from
# openstick-web-setup.service, and does nothing without answers.
#
# Sector 2048: "OPENSTICK-SETUP-1 <bytes> <sha256> <seconds since 1970>" and a newline.
# From sector 2049: that many bytes of name=value lines for setup-on-dongle.sh.
# When there is nothing to do, sector 2048 starts with the word below. The page and
# build_ufi003_image.py look for it, to know that an image can do this.
set -eu
# 2: knows the answers rescue_ssid and rescue_password
ready=OPENSTICK-SETUP-READY-2
disk=/dev/mmcblk0
scripts=/usr/local/lib/openstick-setup
tries=/var/lib/openstick-web-setup.tries
note=/etc/motd.d/openstick-setup
answers=/run/openstick-web-setup.answers

line=$(dd if="$disk" bs=512 skip=2048 count=1 2>/dev/null | tr -d '\000' | head -n 1)
case "$line" in "OPENSTICK-SETUP-1 "*) ;; *) exit 0 ;; esac

# The answers hold passwords, so they do not stay on the storage or in memory
finish() {
    rm -f "$answers" "$tries"
    { printf '%s\n' "$ready"; cat /dev/zero; } | head -c 8192 |
        dd of="$disk" bs=512 seek=2048 count=16 iflag=fullblock conv=notrunc,fsync 2>/dev/null
}
tell() {
    mkdir -p "${note%/*}"
    printf '%s\n' "The setup from the web flasher did not finish: $1" \
        "Details: sudo cat /var/log/openstick-screen.log" > "$note"
    echo "[-] $1" >&2
}

# shellcheck disable=SC2086
set -- $line
size=${2:-} sum=${3:-} now=${4:-0}
case "$size" in ''|*[!0-9]*|?????*) size=0 ;; esac
(umask 077; dd if="$disk" bs=512 skip=2049 count=15 2>/dev/null | head -c "$size" > "$answers")
if [ "$size" -eq 0 ] || [ "$size" -gt 7680 ] || [ "$(sha256sum < "$answers" | cut -d' ' -f1)" != "$sum" ]; then
    finish
    tell "the answers were damaged. Send them again from the web flasher."
    exit 1
fi

# The setup expects a stick that has finished starting. Wi-Fi loads its firmware first.
timeout 180 systemctl is-system-running --wait >/dev/null 2>&1 || true
waited=0
until { [ -e /sys/class/net/wlan0 ] && [ -e /sys/class/net/usb0 ]; } || [ "$waited" -ge 90 ]; do
    waited=$((waited + 1))
    sleep 1
done

# Pulling the stick out halfway is normal, so the next start tries again, but not for ever
count=$(cat "$tries" 2>/dev/null || echo 0)
case "$count" in ''|*[!0-9]*) count=0 ;; esac
if [ "$count" -ge 3 ]; then
    finish
    tell "it was interrupted three times."
    exit 1
fi
echo "$((count + 1))" > "$tries"
sync

rm -f "$note"
code=0
sh "$scripts/detached.sh" setup-on-dongle.sh --answers "$now" < "$answers" || code=$?
finish
# 3: done, with a new SSH identity
case "$code" in
    0|3) echo "[+] The stick is set up." ;;
    *) tell "$(sed -n 's/^\[-\] //p' /var/log/openstick-screen.log 2>/dev/null | tail -n 1)"; exit 1 ;;
esac
