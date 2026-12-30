#!/bin/sh
# Give the dongle's hotspot a name and password of its own, and install the service that starts it
# when nothing else leads to the dongle. Run by setup-on-dongle.sh, which passes both in the
# environment: OPENSTICK_RESCUE_SSID and OPENSTICK_RESCUE_PASSWORD, and starts the service at its end.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
lib=/usr/local/lib/openstick-rescue
etc=/etc/openstick-rescue
conf=/etc/hostapd/hostapd.conf

die() { echo "[-] $*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || die "Run as root."
[ -f "$conf" ] || die "This image has no hotspot ($conf is missing)."
# The same limits as on the PC. hostapd takes both as they are, up to the end of the line.
printf %s "$OPENSTICK_RESCUE_SSID" | LC_ALL=C grep -Eqx '[!-~]([ -~]{0,30}[!-~])?' ||
    die "The hotspot's name must be 1 to 32 plain letters, numbers and signs."
printf %s "$OPENSTICK_RESCUE_PASSWORD" | LC_ALL=C grep -Eqx '[!-~][ -~]{6,61}[!-~]' ||
    die "The hotspot's password must be 8 to 63 plain letters, numbers and signs, with no space at the start or end."
# This password opens the desktop, so not the one that everyone knows
[ "$OPENSTICK_RESCUE_PASSWORD" != openstick ] || die "Choose another password for the hotspot."

mkdir -p "$etc" "$lib"
# For the reset
if [ ! -e "$etc/hostapd.conf.original" ]; then
    cp -p "$conf" "$etc/original.new"
    sync
    mv "$etc/original.new" "$etc/hostapd.conf.original"
fi
(
    umask 077
    grep -Ev '^(ssid|ssid2|wpa_passphrase|wpa_psk)=' "$etc/hostapd.conf.original" > "$conf.new"
    printf 'ssid=%s\nwpa_passphrase=%s\n' "$OPENSTICK_RESCUE_SSID" "$OPENSTICK_RESCUE_PASSWORD" >> "$conf.new"
)
sync
mv "$conf.new" "$conf"

install -m 644 "$here/openstick-rescue.py" "$here/../wifi-client.sh" "$here/../wifi-hotspot.sh" "$lib/"
install -m 644 "$here/openstick-rescue.service" /etc/systemd/system/
systemctl daemon-reload
systemctl -q enable openstick-rescue.service
# Only if it is on now
systemctl try-restart hostapd.service
