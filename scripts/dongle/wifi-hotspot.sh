#!/bin/sh
# Turn the hotspot back on after wifi-client.sh. Runs on the dongle as root:
#   sudo sh wifi-hotspot.sh
set -eu

BACKUP=/root/hotspot-backup
NETWORK_FILE=/etc/systemd/network/10-wlan0.network
UNMANAGED_CONF=/etc/NetworkManager/conf.d/99-unmanage-wlan0.conf

die() { echo "[-] $*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "Run as root: sudo sh $0"

# Check both files are available before changing anything.
for file in "$NETWORK_FILE" "$UNMANAGED_CONF"; do
    [ -f "$file" ] || [ -f "$BACKUP/${file##*/}" ] ||
        die "Missing $file and its copy in $BACKUP. Nothing was changed."
done

# The service that starts the hotspot when nothing else works would be in the way. It sets
# OPENSTICK_RESCUE when it is the one that runs this.
rescue=n
if [ -z "${OPENSTICK_RESCUE:-}" ] && systemctl is-active --quiet openstick-rescue.service; then rescue=y; fi

echo "[*] Turning the hotspot on. An SSH session over Wi-Fi will drop now."
# Finish the switch even if that session goes away: log to a file, report on the terminal if it is still there.
trap '' HUP PIPE
exec 3>&2 >/var/log/wifi-hotspot.log 2>&1 </dev/null
report() { echo "$*" >&3 2>/dev/null || true; }
trap '[ $? -eq 0 ] || report "[-] Failed, see /var/log/wifi-hotspot.log"
    [ "$rescue" = n ] || systemctl --no-block start openstick-rescue.service' EXIT
[ "$rescue" = n ] || systemctl stop openstick-rescue.service

nmcli device disconnect wlan0 || true

for file in "$NETWORK_FILE" "$UNMANAGED_CONF"; do
    if [ -f "$BACKUP/${file##*/}" ]; then
        mv "$BACKUP/${file##*/}" "$file"
    fi
done

if nmcli -g NAME connection show | grep -qx hotspot; then
    nmcli connection modify hotspot connection.autoconnect yes
fi

# Reload, not restart: a restart also resets USB networking and cuts an SSH session.
nmcli general reload conf
# A missing wlan0 must not stop this: the services below pick it up at the next start
ip addr flush dev wlan0 || true
networkctl reload
networkctl reconfigure wlan0 || true
# NetworkManager may already run a DNS server on 127.0.0.1, which would stop this one.
conf=/etc/dnsmasq.d/hotspot.conf
grep -qx 'except-interface=lo' "$conf" || echo 'except-interface=lo' >> "$conf"
systemctl enable --now hostapd.service dnsmasq-hotspot.service

report "[+] Hotspot is on (SSID $(sed -n 's/^ssid=//p' /etc/hostapd/hostapd.conf 2>/dev/null), 192.168.4.1)."
