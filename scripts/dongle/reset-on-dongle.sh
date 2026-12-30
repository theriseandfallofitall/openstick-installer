#!/bin/sh
# Put the dongle back to how it was right after flashing: removes the desktop, the extras and
# their packages, the USB drive and saved Wi-Fi networks, turns the hotspot on and sets the login
# password to 1. Normally started from the PC: run.bat --reset (or ./run.sh --reset).
#   sudo sh reset-on-dongle.sh --yes
set -eu
here=$(cd "$(dirname "$0")" && pwd)
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo sh $0 --yes" >&2; exit 1; }
[ "${1:-}" = --yes ] || { echo "This removes the desktop, extras, USB drive and Wi-Fi settings. To go ahead: sudo sh $0 --yes" >&2; exit 2; }

. "$here/apt-progress.sh"

# First work out what to remove, before changing anything: exactly the packages that the
# desktop and extras added, from apt's own log. The log gives every package an architecture,
# also those that have none, so leave that off.
apt_repair
added=$(zcat -f /var/log/apt/history.log* 2>/dev/null | awk '
    /^Start-Date:/ { ours = 0 }
    /^Commandline:/ { ours = /tigervnc-standalone-server|Openstick::Setup/ }
    ours && /^Install:/ {
        sub(/^Install: /, ""); gsub(/\([^)]*\)/, ""); gsub(/:[a-z0-9]+/, ""); gsub(/,/, " "); print
    }' | tr -s ' ' '\n' | sort -u)
installed='' leftover='' unused=''
for package in $added; do
    case "$(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null)" in
        ''|?n*) ;;
        ?c*) leftover="$leftover $package" ;;
        *) installed="$installed $package" ;;
    esac
done
remove=$leftover
if [ -n "$installed" ]; then
    # Leave out anything that other packages now need: ask apt what nothing else depends on.
    # This works on a copy of apt's notes on what was asked for, so nothing changes yet.
    states=$(mktemp)
    cat /var/lib/apt/extended_states > "$states" 2>/dev/null || true
    # shellcheck disable=SC2086
    apt-mark -o Dir::State::extended_states="$states" auto $installed >/dev/null
    unused=$(apt-get -s -o Dir::State::extended_states="$states" -o APT::AutoRemove::RecommendsImportant=false \
        -o APT::AutoRemove::SuggestsImportant=false autoremove | awk '$1 == "Remv" { print $2 }' | tr '\n' ' ')
    rm -f "$states"
    for package in $installed; do
        case " $unused " in *" $package "*) remove="$remove $package" ;; esac
    done
fi
# shellcheck disable=SC2086
set -- $remove
if [ "$#" -gt 0 ]; then
    others=$(apt-get -s purge "$@" | awk '$1 == "Purg" || $1 == "Remv" { print $2 }' | while read -r name; do
        case " $remove $unused " in (*" ${name%%:*} "*) ;; (*) echo "$name" ;; esac
    done)
    if [ -n "$others" ]; then
        # shellcheck disable=SC2086
        echo "[-] Nothing was removed, because these packages would go too:" $others >&2
        exit 1
    fi
fi

echo "[*] Removing the desktop and extras"
units="openstick-novnc.socket openstick-novnc.service openstick-desktop-proxy.socket openstick-desktop-proxy.service openstick-desktop.service openstick-zram.service"
for unit in $units; do
    [ ! -e "/etc/systemd/system/$unit" ] || systemctl disable --now "$unit" 2>/dev/null || true
    rm -f "/etc/systemd/system/$unit"
done
rm -rf /etc/openstick-desktop /var/lib/openstick-desktop /etc/X11/icewm/themes/OpenStick
rmdir /etc/X11/icewm/themes 2>/dev/null || true
for f in theme prefoverride menu; do
    if grep -qs openstick-desktop "/etc/X11/icewm/$f"; then rm -f "/etc/X11/icewm/$f"; fi
done
# A wallpaper picked from the menu, whose picture goes too
for f in /home/user/.icewm/prefoverride /home/user/.config/icewm/prefoverride; do
    if [ -f "$f" ]; then sed -i '/openstick-desktop\/wallpapers/d' "$f"; fi
done

# Only a Tailscale that the setup installed
if [ -e /etc/apt/sources.list.d/openstick-tailscale.list ]; then
    rm -f /usr/share/keyrings/tailscale-archive-keyring.gpg
    timeout 20 tailscale logout 2>/dev/null || true
fi

if [ "$#" -gt 0 ]; then
    echo "    $# packages, which takes a few minutes"
    apt_run purge -y "$@"
fi

rm -f /etc/apt/apt.conf.d/99openstick-updates /etc/apt/sources.list.d/openstick-tailscale.list \
    /etc/samba/openstick-share.conf
if [ -e /etc/samba/smb.conf ]; then sed -i '\#^include = /etc/samba/openstick-share.conf$#d' /etc/samba/smb.conf; fi

echo "[*] Restoring the default network settings"
if [ -e /etc/systemd/system/openstick-rescue.service ]; then
    systemctl disable --now openstick-rescue.service 2>/dev/null || true
    rm -f /etc/systemd/system/openstick-rescue.service
fi
if [ -s /etc/openstick-rescue/hostapd.conf.original ]; then
    mv /etc/openstick-rescue/hostapd.conf.original /etc/hostapd/hostapd.conf
    systemctl try-restart hostapd.service || true
fi
rm -rf /etc/openstick-rescue /usr/local/lib/openstick-rescue
rm -f /etc/NetworkManager/dnsmasq-shared.d/openstick-no-gateway.conf \
    /etc/NetworkManager/conf.d/openstick-wifi-power.conf
nmcli -t -f UUID,TYPE,NAME connection show | while IFS=: read -r uuid type name; do
    if [ "$type" = 802-11-wireless ] && [ "$name" != hotspot ]; then
        nmcli connection delete "$uuid" >/dev/null
    fi
done
sh "$here/wifi-hotspot.sh" </dev/null

echo 'user:1' | chpasswd
rm -f /etc/ssh/openstick-own-host-keys /etc/motd.d/openstick-setup
# Only the copy the installer made, never someone's own clone
case "$here" in /home/*/openstick-setup) rm -rf "$here" ;; esac

echo "[+] Reset. The login password is 1 again. The USB connection now restarts."
# Detached and delayed, because this drops USB networking and this session with it
systemd-run --quiet --collect --on-active=3 --timer-property=AccuracySec=100ms sh -c "
    systemctl disable --now openstick-usb-drive 2>/dev/null
    rm -rf /etc/systemd/system/openstick-usb-drive.service /usr/local/lib/openstick-desktop
    systemctl daemon-reload
    systemctl restart usb-gadget"
