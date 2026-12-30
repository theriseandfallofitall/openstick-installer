#!/bin/sh
# Open the dongle's desktop whenever it is plugged in, for this Linux user:
#   sh open-automatically-linux.sh on|off
# It never runs anything from the drive: it reads the password and opens a fixed address.
set -eu
dir=${XDG_DATA_HOME:-$HOME/.local/share}/openstick
entry=${XDG_CONFIG_HOME:-$HOME/.config}/autostart/openstick.desktop
page() {
    for f in "/media/$(id -un)"/* "/run/media/$(id -un)"/* /media/*; do
        if [ -r "$f/Open Desktop (any computer).html" ]; then
            echo "$f/Open Desktop (any computer).html"
            return
        fi
    done
}
stop() {
    if [ -f "$dir/pid" ]; then
        pid=$(cat "$dir/pid")
        # After a restart the number can belong to another program
        if grep -q autoopen.sh "/proc/$pid/cmdline" 2>/dev/null; then kill "$pid" 2>/dev/null || true; fi
        rm -f "$dir/pid"
    fi
}
case "${1:-}" in
on)
    stop
    mkdir -p "$dir" "$(dirname "$entry")"
    cp "$0" "$dir/autoopen.sh"
    printf '[Desktop Entry]\nType=Application\nName=OpenStick desktop\nExec=sh "%s" watch\n' "$dir/autoopen.sh" > "$entry"
    nohup sh "$dir/autoopen.sh" watch >/dev/null 2>&1 &
    echo $! > "$dir/pid"
    echo "On. The desktop opens each time the dongle is plugged in." ;;
off)
    stop
    rm -f "$entry" "$dir/autoopen.sh"
    rmdir "$dir" 2>/dev/null || true
    echo "Off." ;;
watch)
    echo $$ > "$dir/pid"
    seen=
    while :; do
        found=$(page)
        if [ -n "$found" ] && [ -z "$seen" ]; then
            password=$(sed -n 's/.*#password=\([0-9a-f]\{8\}\)".*/\1/p' "$found" | head -n 1)
            if [ -n "$password" ]; then
                n=0
                until ping -c1 -W1 192.168.5.1 >/dev/null 2>&1 || [ "$n" -ge 30 ]; do n=$((n + 1)); sleep 1; done
                xdg-open "http://192.168.5.1:6080/vnc.html?autoconnect=true&resize=remote#password=$password" || true
            fi
        fi
        seen=$found
        sleep 3
    done ;;
*)
    echo "usage: sh $0 on|off" >&2; exit 2 ;;
esac
