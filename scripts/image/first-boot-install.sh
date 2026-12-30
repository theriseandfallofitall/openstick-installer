# Sourced by add_packages_to_rootfs.sh. $1 is the mounted root file system.
# The unit is enabled with the link "systemctl enable" would make, without running systemd.
first_boot_link=etc/systemd/system/multi-user.target.wants/openstick-first-boot.service

install_first_boot() {
    mkdir -p "$1/usr/local/sbin" "$1/etc/systemd/system/multi-user.target.wants"
    cp "$repo/scripts/image/openstick-first-boot.sh" "$1/usr/local/sbin/openstick-first-boot"
    chmod 755 "$1/usr/local/sbin/openstick-first-boot"
    cp "$repo/scripts/image/openstick-first-boot.service" "$1/etc/systemd/system/"
    chmod 644 "$1/etc/systemd/system/openstick-first-boot.service"
    ln -sfn ../openstick-first-boot.service "$1/$first_boot_link"
    # With the marker in the image, no stick would ever get its own keys
    rm -f "$1/etc/ssh/openstick-own-host-keys"
}

check_first_boot() {
    if [ -x "$1/usr/local/sbin/openstick-first-boot" ] &&
        [ -s "$1/etc/systemd/system/openstick-first-boot.service" ] &&
        [ -L "$1/$first_boot_link" ] && [ -s "$1/$first_boot_link" ] &&
        [ ! -e "$1/etc/ssh/openstick-own-host-keys" ]; then
        return 0
    fi
    echo "The image would not give each stick its own SSH keys." >&2
    return 1
}
