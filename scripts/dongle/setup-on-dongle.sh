#!/bin/sh
# Wi-Fi, desktop, extras and USB launcher drive in one go. Runs on the dongle as root.
# Started from the PC by "run.bat --setup" or "./run.sh --setup", which asks the questions
# and sends the answers as name=value lines on stdin, ending with "end=1".
#   sudo sh setup-on-dongle.sh --answers [current time in seconds since 1970]
# Safe to run again to change an answer.
# Exit code 3: done, and the dongle has a new SSH identity. 4: something did not work. 5: both.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
. "$here/apt-progress.sh"
. "$here/packages.sh"
NO_GATEWAY=/etc/NetworkManager/dnsmasq-shared.d/openstick-no-gateway.conf

die() { echo "[-] $*" >&2; exit 4; }
online() { ping -c1 -W5 deb.debian.org >/dev/null 2>&1; }
# One lost packet, or a network that has only just come up, is not "no internet"
wait_online() {
    tries=0
    until online; do
        tries=$((tries + 1))
        if [ "$tries" -ge 8 ]; then
            # Some networks block ping
            timeout 30 /usr/lib/apt/apt-helper download-file \
                http://deb.debian.org/debian/README /run/openstick-online >/dev/null 2>&1
            return
        fi
        sleep 2
    done
}

[ "$(id -u)" -eq 0 ] || die "Run as root: sudo sh $0"
[ "${1:-}" = --answers ] || die "Run this from the PC: run.bat --setup, or ./run.sh --setup"

# Secrets come in on stdin, so they are never arguments, files or log lines.
OPENSTICK_SSID='' OPENSTICK_WIFI_PASSWORD='' OPENSTICK_SAMBA_PASSWORD='' new_password=
OPENSTICK_RESCUE_SSID='' OPENSTICK_RESCUE_PASSWORD=''
drive_name='' extras='' problem='' complete=n
# drive empty: not asked, so leave it as it is
wifi=n rescue=n desktop=n drive='' share=n password=n
while IFS= read -r line; do
    value=${line#*=}
    case "$line" in
        ssid=*) OPENSTICK_SSID=$value; wifi=y ;;
        wifi_password=*) OPENSTICK_WIFI_PASSWORD=$value ;;
        rescue_ssid=*) OPENSTICK_RESCUE_SSID=$value; rescue=y ;;
        rescue_password=*) OPENSTICK_RESCUE_PASSWORD=$value ;;
        login_password=*) new_password=$value; password=y ;;
        desktop=y) desktop=y ;;
        drive=y|drive=n) drive=$value ;;
        drive_name=*) drive_name=$value ;;
        share=y) share=y ;;
        extras=*) extras=$value ;;
        samba_password=*) OPENSTICK_SAMBA_PASSWORD=$value ;;
        end=1) complete=y ;;
    esac
done
exec </dev/null
[ "$complete" = y ] || die "The answers did not arrive completely. Nothing was changed."

# No clock battery: a date in the past makes apt reject its package lists.
now=${2:-0}
case "$now" in ''|*[!0-9]*) now=0 ;; esac
if [ "$(date +%s)" -lt "$now" ]; then
    date -u -s "@$now" >/dev/null
fi

# After a flash the timers start at once and would slow the setup down, and the last one would use
# the radio at the same time. They go on when the setup ends.
timers=
for timer in apt-daily.timer apt-daily-upgrade.timer fstrim.timer openstick-rescue.service; do
    if systemctl is-active --quiet "$timer"; then timers="$timers $timer"; fi
done
# shellcheck disable=SC2086
[ -z "$timers" ] || systemctl stop $timers || true

# The image can carry SSH host keys that every dongle flashed with it shares.
new_identity=n
# Whatever goes wrong after this, the PC has to be told about the new identity
# shellcheck disable=SC2154
trap 'code=$?; [ -z "$timers" ] || systemctl start $timers || true; if [ "$new_identity" = y ]; then case $code in 0) exit 3 ;; 3|5) ;; *) exit 5 ;; esac; fi' EXIT
if [ ! -e /etc/ssh/openstick-own-host-keys ]; then
    echo "[*] Creating this dongle's own SSH identity"
    new_identity=y
    # Made next to the old keys and then moved over them: without any key, SSH would not start
    # again after a power cut here
    fresh=/etc/ssh/openstick-new-keys
    rm -rf "$fresh"
    mkdir -p "$fresh/etc/ssh"
    ssh-keygen -A -f "$fresh" >/dev/null
    sync
    (cd "$fresh/etc/ssh" && mv -f ssh_host_* /etc/ssh/)
    rm -rf "$fresh"
    # The machine id is shared in the same way. The new one is used from the next start.
    rm -f /etc/machine-id /var/lib/dbus/machine-id
    systemd-machine-id-setup >/dev/null 2>&1 || true
    cp /etc/machine-id /var/lib/dbus/machine-id 2>/dev/null || true
    touch /etc/ssh/openstick-own-host-keys
    sync
    systemctl restart ssh
fi

if [ "$password" = y ]; then
    echo "[*] New login password"
    # Before Wi-Fi, so the dongle does not go on a network with a password you wanted gone
    printf 'user:%s\n' "$new_password" | chpasswd ||
        die "The login password was not changed, so the setup stopped here."
    new_password=
fi

if [ "$rescue" = y ]; then
    # Before Wi-Fi: if that does not work, the hotspot that comes back has the new name already
    echo "[*] The dongle's own hotspot"
    export OPENSTICK_RESCUE_SSID OPENSTICK_RESCUE_PASSWORD
    # With the name of your own Wi-Fi, phones and the dongle would mix the two up
    if [ "$OPENSTICK_RESCUE_SSID" != "$OPENSTICK_SSID" ] && sh "$here/rescue/setup.sh"; then
        timers="$timers openstick-rescue.service"
    else
        problem="$problem The hotspot was not set up."
        rescue=n
    fi
    unset OPENSTICK_RESCUE_SSID OPENSTICK_RESCUE_PASSWORD
fi

if [ "$wifi" = y ]; then
    echo "[*] Wi-Fi"
    export OPENSTICK_SSID OPENSTICK_WIFI_PASSWORD
    sh "$here/wifi-client.sh" || problem="$problem Wi-Fi was not joined."
    unset OPENSTICK_SSID OPENSTICK_WIFI_PASSWORD
fi

if [ "$drive" = y ]; then
    # What FAT allows: 11 characters, capitals
    drive_name=$(printf %s "$drive_name" | tr 'a-z' 'A-Z' | tr -cd 'A-Z0-9 _-' | cut -c1-11 | sed 's/^ *//; s/ *$//')
    [ -n "$drive_name" ] || drive_name=OPENSTICK
    mkdir -p /etc/openstick-desktop
    printf '%s\n' "$drive_name" > /etc/openstick-desktop/drive-name
fi
# What the choices need and the image does not already have
parts=$extras
[ "$desktop" = n ] || parts="desktop $parts"
[ "$rescue" = n ] || parts="$parts rescue"
packages='' internet=y
for part in $parts; do
    if [ "$part" = tailscale ] && command -v tailscale >/dev/null 2>&1; then continue; fi
    for package in $(packages_for "$part"); do
        case "$(dpkg-query -W -f='${db:Status-Abbrev}' "$package" 2>/dev/null)" in
            ii*) ;;
            *) packages="$packages $package" ;;
        esac
    done
done
if [ -z "$packages" ]; then
    export OPENSTICK_INSTALLED=1
else
    wait_online || internet=n
fi
if [ -n "$packages" ] && [ "$internet" = y ]; then
    # The image says "stable". When the next Debian becomes stable, apt would refuse to update.
    codename=$(sed -n 's/^VERSION_CODENAME=//p' /etc/os-release 2>/dev/null || true)
    if [ -n "$codename" ] && [ -f /etc/apt/sources.list ]; then
        sed -i -E "s#^(deb [^ ]*//deb\.debian\.org/[^ ]* )stable(-[a-z]+)? #\1$codename\2 #" /etc/apt/sources.list
    fi
    # Compressed swap, because a large install needs more memory than the dongle has
    sh "$here/desktop/openstick-zram" 2>/dev/null || true
    # One download and one install for everything chosen, which saves apt a start for each part
    echo "[*] Packages for: $parts (the first install takes several minutes)"
    # shellcheck disable=SC2086
    if apt_run update &&
        apt_run install -o Openstick::Setup=1 -y --no-install-recommends $packages; then
        export OPENSTICK_INSTALLED=1
    else
        echo "[!] That did not work in one go, so each part is now installed by itself."
    fi
fi
if [ "$desktop" = y ]; then
    echo "[*] Desktop"
    if [ "$internet" = n ]; then
        problem="$problem The desktop was not installed: the dongle has no internet."
    elif ! OPENSTICK_SETUP=1 sh "$here/desktop/setup.sh"; then
        problem="$problem The desktop install failed, see above."
    fi
fi
if [ -n "$extras" ]; then
    echo "[*] Extras"
    export OPENSTICK_SAMBA_PASSWORD
    # shellcheck disable=SC2086
    if [ "$internet" = n ]; then
        problem="$problem Extras need internet access."
    elif ! sh "$here/extras.sh" $extras; then
        problem="$problem Some extras were not installed."
    fi
    unset OPENSTICK_SAMBA_PASSWORD
fi

if [ "$rescue" = y ] && ! command -v python3 >/dev/null; then
    problem="$problem The hotspot's page needs Python, which was not installed."
fi

if [ ! -e /etc/systemd/system/openstick-usb-drive.service ]; then
    drive=n
elif [ -z "$drive" ]; then
    if systemctl is-enabled --quiet openstick-usb-drive; then drive=y; else drive=n; fi
fi

if [ "$share" = y ]; then
    rm -f "$NO_GATEWAY"
else
    # Hand out an address only: no router (3) and no DNS server (6).
    printf 'dhcp-option=3\ndhcp-option=6\n' > "$NO_GATEWAY"
fi
if [ "$drive" = y ]; then
    systemctl -q enable openstick-usb-drive
elif [ -e /etc/systemd/system/openstick-usb-drive.service ]; then
    systemctl -q disable openstick-usb-drive
fi

echo
if [ -n "$problem" ]; then echo "[-] Not everything worked. $problem Run this again to retry."; fi
echo "[+] Done. The USB connection now restarts, which takes a few seconds."
if [ "$drive" = y ]; then
    echo "    Then open the USB drive named $(cat /etc/openstick-desktop/drive-name 2>/dev/null || echo OPENSTICK) and double-click \"Open Desktop\"."
    echo "    To have it open by itself on this computer, run \"Open automatically\" there."
fi
# Detached and delayed, because this drops USB networking and this session with it.
# Re-attaching also makes the computer ask for its network settings again.
if [ "$drive" = y ]; then after="systemctl start openstick-usb-drive"; else after=true; fi
systemd-run --quiet --collect --on-active=3 --timer-property=AccuracySec=100ms sh -c "
    systemctl stop openstick-usb-drive 2>/dev/null
    systemctl restart usb-gadget
    $after"
[ -z "$problem" ] || exit 4
# From an earlier try by openstick-web-setup
rm -f /etc/motd.d/openstick-setup
