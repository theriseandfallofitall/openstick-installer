#!/bin/sh
# Install optional extras on the dongle. Needs internet access.
#   sudo sh extras.sh tools updates samba tailscale browser      (any of these)
# Normally started by setup-on-dongle.sh. reset-on-dongle.sh removes them again.
set -eu
[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo sh $0 $*" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
. "$here/apt-progress.sh"
. "$here/packages.sh"
failed=

# The Openstick::Setup option does nothing in apt itself. It marks the entry in apt's log,
# which is how the reset knows which packages were added here.
install_now() { apt_run install -o Openstick::Setup=1 -y --no-install-recommends "$@"; }
# setup-on-dongle.sh sets OPENSTICK_INSTALLED when it has already installed these for every choice
# shellcheck disable=SC2046
get() { [ -n "${OPENSTICK_INSTALLED:-}" ] || install_now $(packages_for "$1"); }

extra_tools() { get tools; }

extra_updates() {
    get updates || return 1
    printf 'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n' \
        > /etc/apt/apt.conf.d/99openstick-updates
    # Only delays a shutdown during an update, for 9 MB of memory. The updates run from a timer.
    systemctl disable --now unattended-upgrades 2>/dev/null || true
}

extra_samba() {
    get samba || return 1
    install -d -o user -g user /home/user/Shared
    # Home networks only. 10.x is left out because mobile networks use it too, unless it is
    # the Wi-Fi network the dongle is on now.
    wifi_net=$(ip -4 route show dev wlan0 scope link 2>/dev/null | awk '$1 ~ /\// { print $1; exit }')
    cat > /etc/samba/openstick-share.conf <<CONF
[global]
hosts allow = 127. 172.16.0.0/12 192.168. $wifi_net
hosts deny = ALL

# Debian also shares whole home folders by default
[homes]
available = no

[Shared]
path = /home/user/Shared
valid users = user
read only = no
CONF
    line='include = /etc/samba/openstick-share.conf'
    grep -qxF "$line" /etc/samba/smb.conf || printf '\n%s\n' "$line" >> /etc/samba/smb.conf
    if [ -n "${OPENSTICK_SAMBA_PASSWORD:-}" ]; then
        printf '%s\n%s\n' "$OPENSTICK_SAMBA_PASSWORD" "$OPENSTICK_SAMBA_PASSWORD" | smbpasswd -s -a user || return 1
    elif [ -t 0 ]; then
        echo "Choose a password for the shared folder:"
        smbpasswd -a user || return 1
    else
        echo "[!] The shared folder has no password yet, so it cannot be opened. Run: sudo smbpasswd -a user"
    fi
    # Only needed for name lookups by very old Windows versions
    systemctl disable --now nmbd 2>/dev/null || true
    systemctl -q enable smbd 2>/dev/null && systemctl restart smbd || return 1
    printf '%s\n' '[+] Shared folder: \\<dongle address>\Shared, user name: user'
}

# Only Tailscale's own list: Debian's has just been fetched
update_tailscale() {
    apt_run update -o Dir::Etc::sourcelist=/etc/apt/sources.list.d/openstick-tailscale.list \
        -o Dir::Etc::sourceparts=- -o APT::Get::List-Cleanup=0
}

extra_tailscale() {
    if command -v tailscale >/dev/null 2>&1; then echo "[+] Tailscale is already installed."; return 0; fi
    # Not in Debian: this adds Tailscale's own package source
    get tailscale || return 1
    . /etc/os-release
    url=https://pkgs.tailscale.com/stable/debian/$VERSION_CODENAME
    fetch="curl -fsS --connect-timeout 15 --max-time 60"
    if ! $fetch "$url.noarmor.gpg" -o /usr/share/keyrings/tailscale-archive-keyring.gpg ||
        ! $fetch "$url.tailscale-keyring.list" -o /etc/apt/sources.list.d/openstick-tailscale.list ||
        ! update_tailscale || ! install_now tailscale; then
        # A broken package source would make every later update fail
        rm -f /etc/apt/sources.list.d/openstick-tailscale.list /usr/share/keyrings/tailscale-archive-keyring.gpg
        return 1
    fi
    if [ ! -c /dev/net/tun ] && ! modprobe tun 2>/dev/null; then
        # This kernel has no tunnel device
        sed -i 's/^FLAGS=.*/FLAGS="--tun=userspace-networking"/' /etc/default/tailscaled
    fi
    # Of no use before signing in, and it takes 21 MB of memory
    systemctl disable --now tailscaled 2>/dev/null || true
    echo "[+] Tailscale is installed. To start it and sign in, run on the dongle:"
    echo "    sudo systemctl enable --now tailscaled && sudo tailscale up"
}

extra_browser() { get browser; }

[ -n "${OPENSTICK_INSTALLED:-}" ] || apt_run update
for extra in "$@"; do
    case "$extra" in
        tools|updates|samba|tailscale|browser)
            echo "[*] Extra: $extra"
            "extra_$extra" || failed="$failed $extra" ;;
        *) echo "[-] Unknown extra: $extra" >&2; failed="$failed $extra" ;;
    esac
done
[ -z "$failed" ] || { echo "[-] Not installed:$failed" >&2; exit 1; }
