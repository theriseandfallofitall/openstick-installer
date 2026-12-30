#!/bin/sh
# Switch an OpenStick dongle from hotspot to Wi-Fi client. Runs on the dongle as root:
#   sudo sh wifi-client.sh
# There is one radio, so the hotspot is turned off. Undo with wifi-hotspot.sh.
set -eu

BACKUP=/root/hotspot-backup
NETWORK_FILE=/etc/systemd/network/10-wlan0.network
UNMANAGED_CONF=/etc/NetworkManager/conf.d/99-unmanage-wlan0.conf
POWER_CONF=/etc/NetworkManager/conf.d/openstick-wifi-power.conf

die() { echo "[-] $*" >&2; exit 1; }
wlan_state() { nmcli -g GENERAL.STATE device show wlan0 2>/dev/null || true; }

[ "$(id -u)" -eq 0 ] || die "Run as root: sudo sh $0"
[ -n "${OPENSTICK_SSID:-}" ] || [ -t 0 ] || die "Run from an interactive terminal (use ssh -t)."
command -v nmcli >/dev/null || die "nmcli not found."
# Started again at the end. The service itself uses this script too, and sets OPENSTICK_RESCUE.
rescue=n
if [ -z "${OPENSTICK_RESCUE:-}" ] && systemctl is-active --quiet openstick-rescue.service; then rescue=y; fi
if [ -z "${OPENSTICK_RESCUE:-}" ] && ss -Htn state established '( sport = :22 )' | grep -q '192\.168\.4\.1'; then
    die "An SSH session is using the hotspot. Log out of it and connect over USB (192.168.5.1)."
fi

profile=/etc/NetworkManager/system-connections/openstick-wifi.nmconnection
previous=/root/openstick-wifi.previous
changed=0
# During the setup nobody is there to repair things: leave a working network after any failure
go_back() {
    code=$?
    trap - EXIT
    trap '' HUP INT TERM PIPE
    set +e
    [ "$code" -eq 0 ] || [ -z "${OPENSTICK_SSID:-}" ] || restore
    # Last, so that it finds the network from before in its place
    [ "$rescue" = n ] || systemctl --no-block start openstick-rescue.service
    exit "$code"
}
restore() {
    if [ -f "$previous" ]; then mv "$previous" "$profile"; fi
    if [ "$changed" -eq 1 ]; then
        echo "[*] Turning the hotspot back on..."
        sh "$(dirname "$0")/wifi-hotspot.sh"
    elif [ -f "$profile" ]; then
        echo "[*] Going back to the Wi-Fi network from before..."
        nmcli connection load "$profile"
        nmcli connection up openstick-wifi >/dev/null 2>&1 || echo "[!] That did not connect either." >&2
    fi
}
# Left by a power cut halfway: the network from before is the one that worked
if [ -f "$previous" ]; then
    mv "$previous" "$profile"
    nmcli connection load "$profile" || true
fi
trap go_back EXIT
trap 'exit 130' HUP INT TERM PIPE
[ "$rescue" = n ] || systemctl stop openstick-rescue.service

for unit in hostapd.service dnsmasq-hotspot.service; do
    if systemctl is-active --quiet "$unit" || systemctl is-enabled --quiet "$unit"; then
        systemctl -q disable --now "$unit" 2>/dev/null
        changed=1
    fi
done

if nmcli -g NAME connection show | grep -qx hotspot; then
    nmcli connection modify hotspot connection.autoconnect no
fi

for file in "$NETWORK_FILE" "$UNMANAGED_CONF"; do
    if [ -f "$file" ]; then
        mkdir -p "$BACKUP"
        mv "$file" "$BACKUP/"
        changed=1
    fi
done

case "$(wlan_state)" in *unmanaged*) changed=1 ;; esac

# With power saving on, answers took 200 to 300 ms on this radio instead of 2 to 4
printf '[connection]\nwifi.powersave=2\n' > "$POWER_CONF"

# Skipped on a second run, so an existing Wi-Fi connection is not dropped.
if [ "$changed" -eq 1 ]; then
    echo "[*] Turning the hotspot off..."
    # Without wlan0 the wait below ends this, and the hotspot comes back
    ip addr flush dev wlan0 || true
    networkctl reload
fi
# Reload, not restart: a restart also resets USB networking and cuts an SSH session.
nmcli general reload conf

echo "[*] Waiting for wlan0..."
tries=0
while :; do
    case "$(wlan_state)" in *disconnected*|*"(connected)"*) break ;; esac
    tries=$((tries + 1))
    [ "$tries" -lt 60 ] || die "wlan0 is not ready. To restore the hotspot: sudo sh wifi-hotspot.sh"
    sleep 1
done

# Returns when the scan is done
nmcli device wifi list ifname wlan0 --rescan yes >/dev/null 2>&1 || sleep 5
# Unattended: setup-on-dongle.sh passes the name and password in the environment.
if [ -n "${OPENSTICK_SSID:-}" ]; then
    security=$(nmcli -t -f SECURITY,SSID device wifi list ifname wlan0 | sed 's/\\\([:\\]\)/\1/g' |
        awk '{ i = index($0, ":") } substr($0, i + 1) == ENVIRON["OPENSTICK_SSID"] { print "found " substr($0, 1, i - 1); exit }')
    case "$security" in *WPA1*|*WPA2*) key=wpa-psk ;; *WPA3*) key=sae ;; *) key=wpa-psk ;; esac
    if [ -f "$profile" ]; then cp -p "$profile" "$previous"; fi
    (
        umask 077
        {
            # The name as a list of byte values, so no character in it needs escaping
            printf '[connection]\nid=openstick-wifi\ntype=wifi\ninterface-name=wlan0\n\n[wifi]\nssid='
            printf %s "$OPENSTICK_SSID" | od -An -v -tu1 | tr -s ' \n' ';' | sed 's/^;//'
            # Not in the scan: probably hidden, so NetworkManager has to ask for it by name
            [ -n "$security" ] || printf '\nhidden=true\n'
            if [ -n "${OPENSTICK_WIFI_PASSWORD:-}" ]; then
                printf '\n\n[wifi-security]\nkey-mgmt=%s\npsk=' "$key"
                printf '%s\n' "$OPENSTICK_WIFI_PASSWORD" | sed 's/\\/\\\\/g; s/^ /\\s/'
            fi
            printf '\n[ipv4]\nmethod=auto\n'
        } > "$profile"
    )
    nmcli connection load "$profile"
    tries=0
    until result=$(LC_ALL=C nmcli connection up openstick-wifi 2>&1); do
        tries=$((tries + 1))
        reason="Check the name, and that the dongle is in range."
        case "$result" in *[Ss]ecrets*) reason="The password is wrong."; tries=3 ;; esac
        if [ "$tries" -ge 3 ]; then
            nmcli connection delete openstick-wifi >/dev/null 2>&1 || rm -f "$profile"
            die "Could not join '$OPENSTICK_SSID'. $reason"
        fi
        sleep 5
    done
    rm -f "$previous"
    echo "[+] Connected. Address on your network:"
    ip -4 -brief addr show wlan0
    exit 0
fi

# Strongest first, each name once. "\\:" is how nmcli writes a ":" inside a name.
names=$(nmcli -t -f SIGNAL,SSID device wifi list ifname wlan0 | sort -t: -k1,1 -rn |
    sed 's/^[0-9]*://; s/\\\([:\\]\)/\1/g' | awk 'NF && !seen[$0]++')
count=$(printf '%s\n' "$names" | grep -c . || true)

while :; do
    echo
    echo "Wi-Fi networks the dongle can see:"
    printf '%s\n' "$names" | awk 'NF { printf "  %2d) %s\n", NR, $0 }'
    echo "   0) Another name (hidden network)"
    printf 'Number, or just Enter to stop: '
    IFS= read -r choice || choice=
    [ -n "$choice" ] || die "Not joined. Run this again, or restore the hotspot: sudo sh wifi-hotspot.sh"
    case "$choice" in *[!0-9]*|????*) echo "Type a number from the list."; continue ;; esac
    hidden=no
    if [ "$choice" -eq 0 ]; then
        printf 'Wi-Fi name (SSID): '
        IFS= read -r ssid || ssid=
        hidden=yes
    elif [ "$choice" -le "$count" ]; then
        ssid=$(printf '%s\n' "$names" | sed -n "${choice}p")
    else
        ssid=
    fi
    if [ -z "$ssid" ]; then echo "Type a number from the list."; continue; fi
    # nmcli asks for the password itself, so it is never an argument, shown or logged.
    if nmcli --ask device wifi connect "$ssid" ifname wlan0 hidden "$hidden"; then break; fi
    echo "[-] Could not join. Check the password and try again."
done

echo "[+] Connected. Address on your network:"
ip -4 -brief addr show wlan0
