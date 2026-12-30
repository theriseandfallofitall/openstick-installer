#!/bin/sh
# The image is a public download, so every stick starts with the same SSH host keys and machine
# id. Gives this one its own, once, before SSH starts. Runs on the dongle as root, started by
# openstick-first-boot.service. Safe to run again after a power cut at any point.
# The marker is the one setup-on-dongle.sh uses, so the setup does not do it a second time.
set -eu
marker=/etc/ssh/openstick-own-host-keys
[ ! -e "$marker" ] || exit 0

# Made next to the old keys and then moved over them: without any key, SSH would not start
# again after a power cut here
fresh=/etc/ssh/openstick-new-keys
rm -rf "$fresh"
mkdir -p "$fresh/etc/ssh"
# Waits until the kernel has enough randomness, so early keys are not weak ones
ssh-keygen -A -f "$fresh" >/dev/null
sync
mv -f "$fresh/etc/ssh"/ssh_host_* /etc/ssh/
rm -rf "$fresh"

# Replaced in one step and never removed: systemd takes a missing /etc/machine-id for a first
# boot and applies its presets. journald and dbus keep the old one until the next start.
id=$(tr -d '-' < /proc/sys/kernel/random/uuid)
[ "${#id}" -eq 32 ]
rm -f /etc/machine-id.openstick
printf '%s\n' "$id" > /etc/machine-id.openstick
chmod 444 /etc/machine-id.openstick
sync
mv -f /etc/machine-id.openstick /etc/machine-id
if [ -d /var/lib/dbus ]; then
    rm -f /var/lib/dbus/machine-id
    ln -s /etc/machine-id /var/lib/dbus/machine-id
fi

# Everything above is on the disk before the marker says so
sync
touch "$marker"
sync
