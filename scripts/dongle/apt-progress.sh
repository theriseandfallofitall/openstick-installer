# Used by the other scripts here:  . apt-progress.sh; apt_run install -y PACKAGE...
# Runs apt-get and shows a progress bar instead of its output, which goes to $apt_log.
# shellcheck shell=sh
apt_log=${apt_log:-/var/log/openstick-setup.log}

# apt_bar LABEL PERCENT SECONDS
apt_bar() {
    bar='' i=0
    while [ "$i" -lt 25 ]; do
        if [ $((i * 4)) -lt "$2" ]; then bar="$bar#"; else bar="$bar-"; fi
        i=$((i + 1))
    done
    printf '\r    %-11s [%s] %3d%%  %02d:%02d' "$1" "$bar" "$2" $(($3 / 60)) $(($3 % 60))
}

# Reads the "kind:package:percent:text" lines that apt writes, then "exit:code".
apt_progress() {
    phase='' last=-1 begin=$(date +%s)
    while IFS=: read -r kind value percent next _; do
        case "$kind" in
            exit)
                if [ -n "$phase" ]; then
                    # apt often stops reporting just short of 100
                    [ "$value" -ne 0 ] || apt_bar "$phase" 100 $(($(date +%s) - begin))
                    echo
                fi
                return "$value" ;;
            dlstatus) if [ "$1" = Checking ]; then now=$1; else now=Downloading; fi ;;
            pmstatus) now=$1 ;;
            *) continue ;;
        esac
        # Some names come as package:arm64
        case "$percent" in *[!0-9.]*) percent=${next:-} ;; esac
        percent=${percent%%.*}
        case "$percent" in ''|*[!0-9]*) continue ;; esac
        if [ "$now" != "$phase" ]; then
            [ -z "$phase" ] || echo
            phase=$now last=-1 begin=$(date +%s)
        fi
        [ "$percent" -gt "$last" ] || continue
        last=$percent
        apt_bar "$phase" "$percent" $(($(date +%s) - begin))
    done
    return 1
}

# Finishes a package install that was cut off, by a power loss for example
apt_repair() {
    DEBIAN_FRONTEND=noninteractive dpkg --force-confdef --force-confold --configure -a \
        >> "$apt_log" 2>&1 < /dev/null || true
}

apt_run() {
    case "$1" in
        update) echo "    Checking the package lists"; label=Checking ;;
        purge|remove) label=Removing ;;
        *) label=Installing ;;
    esac
    apt_repair
    printf '\n== apt-get %s\n' "$*" >> "$apt_log"
    {
        code=0
        LC_ALL=C DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=300 -o Acquire::Languages=none \
            -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
            -o APT::Status-Fd=3 -q "$@" 3>&1 >>"$apt_log" 2>&1 || code=$?
        echo "exit:$code"
    } | apt_progress "$label" && return 0
    echo "[-] apt-get $1 failed. The end of $apt_log:" >&2
    tail -n 15 "$apt_log" >&2
    return 1
}
