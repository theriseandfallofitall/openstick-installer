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

echo "[*] Turning the hotspot on. An SSH session over Wi-Fi will drop now."
# Finish the switch even if that session goes away: log to a file, report on the terminal if it is still there.
trap '' HUP PIPE
exec 3>&2 >/var/log/wifi-hotspot.log 2>&1 </dev/null
report() { echo "$*" >&3 2>/dev/null || true; }
trap '[ $? -eq 0 ] || report "[-] Failed, see /var/log/wifi-hotspot.log"' EXIT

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

report "[+] Hotspot is on (SSID Openstick, 192.168.4.1)."
