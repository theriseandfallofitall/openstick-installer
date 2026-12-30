# Used by the other scripts here:  . packages.sh; packages_for desktop
# The Debian packages behind each choice in the setup.
# shellcheck shell=sh
packages_for() {
    case "$1" in
        desktop) echo tigervnc-standalone-server tigervnc-tools icewm xterm xfonts-base pcmanfm \
            novnc websockify dosfstools mtools ;;
        tools) echo htop tmux git curl nano rsync ;;
        updates) echo unattended-upgrades ;;
        samba) echo samba ;;
        # What adding Tailscale's own package source needs
        tailscale) echo ca-certificates curl ;;
        browser) echo netsurf-gtk ;;
        rescue) echo python3 ;;
    esac
}
