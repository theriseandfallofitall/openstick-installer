#!/bin/sh
# Install the light remote desktop. Run on the dongle, with internet access:
#   sudo sh setup.sh
# The USB drive is installed here but turned on separately, because that
# briefly drops the USB connection:
#   sudo systemctl enable --now openstick-usb-drive
set -eu
[ "$(id -u)" = 0 ] || { echo "Run with sudo" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
lib=/usr/local/lib/openstick-desktop
etc=/etc/openstick-desktop

ice=/etc/X11/icewm

. "$here/../apt-progress.sh"
. "$here/../packages.sh"
# setup-on-dongle.sh has usually installed them already, together with the extras
if [ -z "${OPENSTICK_INSTALLED:-}" ]; then
    apt_run update
    # shellcheck disable=SC2046
    apt_run install -o Openstick::Setup=1 -y --no-install-recommends $(packages_for desktop)
fi

install -d "$lib"
install -d -m 755 "$etc"
for s in openstick-zram openstick-desktop-session openstick-launcher-image openstick-usb-drive openstick-wallpaper; do
    install -m 755 "$here/$s" "$lib/$s"
done
install -d "$lib/launcher"
install -m 644 "$here"/launcher/* "$lib/launcher/"
install -m 644 "$here/Xresources" "$lib/"
install -d "$lib/wallpapers" "$ice/themes/OpenStick"
install -m 644 "$here"/wallpapers/*.png "$lib/wallpapers/"
install -m 644 "$here"/icewm/OpenStick/* "$ice/themes/OpenStick/"
for f in theme prefoverride menu; do
    # Leave a file alone that someone else put there
    if [ ! -e "$ice/$f" ] || grep -q openstick-desktop "$ice/$f"; then
        install -m 644 "$here/icewm/$f" "$ice/$f"
    fi
done
install -m 644 "$here"/*.service "$here"/*.socket /etc/systemd/system/
# Before the socket existed, this service started at boot and held the port
rm -f /etc/systemd/system/multi-user.target.wants/openstick-novnc.service

# Random password per dongle. VNC only uses the first 8 characters.
if [ ! -s "$etc/password" ]; then
    (umask 077; od -An -N4 -tx1 /dev/urandom | tr -d ' \n' > "$etc/password")
fi
(umask 077; tigervncpasswd -f < "$etc/password" > "$etc/vncpasswd")
chown user: "$etc/vncpasswd"

"$lib/openstick-launcher-image"
systemctl daemon-reload
systemctl stop openstick-novnc.service
systemctl -q enable --now openstick-zram.service openstick-desktop-proxy.socket openstick-novnc.socket
if [ -z "${OPENSTICK_SETUP:-}" ]; then
    echo "Done. Turn on the USB launcher drive with:"
    echo "  sudo systemctl enable --now openstick-usb-drive"
fi
