#!/bin/sh
# Install the desktop and basic tools into a rootfs image, so the setup does not have to download
# them. Runs on Linux as root, on ARM64 or with qemu-user-static:
#   sudo sh scripts/add_packages_to_rootfs.sh rootfs.img
# Besides the packages, two services from scripts/image/ are added. One gives each stick its own SSH
# keys and machine id. The other runs the setup in scripts/dongle/, which is also put in the image,
# with the answers given on the web flasher.
set -eu
image=$1
repo=$(cd "$(dirname "$0")/.." && pwd)
. "$repo/scripts/dongle/packages.sh"
. "$repo/scripts/image/first-boot-install.sh"
packages="$(packages_for desktop) $(packages_for tools)"

fsck() { e2fsck -fy "$1" || [ "$?" -le 1 ]; }
root=$(mktemp -d)
cleanup() {
    for dir in dev/pts dev proc sys; do umount "$root/$dir" 2>/dev/null || true; done
    umount "$root" 2>/dev/null || true
    rmdir "$root" 2>/dev/null || true
}
trap cleanup EXIT

truncate -s 3G "$image"
fsck "$image"
resize2fs "$image"
mount -o loop "$image" "$root"
for dir in dev dev/pts proc sys; do mount --bind "/$dir" "$root/$dir"; done
modules=$(ls "$root/lib/modules")

# Use this computer's DNS, and start no services in here
mv "$root/etc/resolv.conf" "$root/etc/resolv.conf.image" 2>/dev/null || true
cat /etc/resolv.conf > "$root/etc/resolv.conf"
printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
chmod 755 "$root/usr/sbin/policy-rc.d"

in_root() { chroot "$root" env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin LC_ALL=C DEBIAN_FRONTEND=noninteractive "$@"; }
apt="apt-get -o Acquire::Languages=none -o Acquire::Retries=3 -o Dpkg::Options::=--force-confold"
codename=$(sed -n 's/^VERSION_CODENAME=//p' "$root/etc/os-release")
sed -i -E "s#^(deb [^ ]*//deb\.debian\.org/[^ ]* )stable(-[a-z]+)? #\1$codename\2 #" "$root/etc/apt/sources.list"
# shellcheck disable=SC2086
{
    in_root $apt update
    in_root $apt -y upgrade
    in_root $apt -y --no-install-recommends install $packages
    in_root $apt clean
}
[ "$(ls "$root/lib/modules")" = "$modules" ] || { echo "The kernel modules changed; boot.img would not match." >&2; exit 1; }
# shellcheck disable=SC2086
in_root dpkg-query -W $packages

install_first_boot "$root"
check_first_boot "$root"
install_web_setup "$root"
check_web_setup "$root"

# The reset removes what apt's history says the setup added. These packages belong to the image.
rm -f "$root"/var/log/apt/* "$root/var/log/dpkg.log" "$root/usr/sbin/policy-rc.d" "$root/etc/resolv.conf"
rm -rf "$root"/var/lib/apt/lists/*
mv "$root/etc/resolv.conf.image" "$root/etc/resolv.conf" 2>/dev/null || true
# Empty space as zeros compresses to nothing
dd if=/dev/zero of="$root/zero" bs=4M 2>/dev/null || true
rm -f "$root/zero"
df -h "$root"
cleanup
trap - EXIT

fsck "$image"
resize2fs -M "$image"
fsck "$image"
blocks=$(dumpe2fs -h "$image" 2>/dev/null | awk '/^Block count:/ { print $3 }')
size=$(dumpe2fs -h "$image" 2>/dev/null | awk '/^Block size:/ { print $3 }')
# The first start needs some room to work in before the file system has grown
resize2fs "$image" "$(((blocks * size + 200 * 1024 * 1024) / 1024))K"
size=$(dumpe2fs -h "$image" 2>/dev/null | awk '/^Block count:/ { c = $3 } /^Block size:/ { print c * $3 }')
truncate -s "$size" "$image"
echo "[+] $image: $((size / 1000000)) MB"
