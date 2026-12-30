#!/usr/bin/python3
"""Keep the dongle reachable: start its own hotspot when nothing else leads to it.

Runs on the dongle as root, from openstick-rescue.service. The hotspot starts when the dongle has power
but no computer on USB, no Wi-Fi network and no SSH session. Its page opens by itself on a phone or
laptop that joins, and leads to the desktop and to the Wi-Fi settings.

There is one radio, so with nobody using the hotspot it is turned off now and then to look for the
usual Wi-Fi. Nothing here is saved: after a restart the dongle first tries that Wi-Fi again.
If wifi-hotspot.sh has turned the hotspot on for good, only the page is added to it.
"""

import hmac
import html
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

IP = "192.168.4.1"
LIB = Path("/usr/local/lib/openstick-rescue")
RUN = Path("/run/openstick-rescue")
HOSTAPD_CONF = "/etc/hostapd/hostapd.conf"
DESKTOP_PASSWORD = Path("/etc/openstick-desktop/password")
NOVNC = "/usr/share/novnc"
SYS = Path("/sys/class")
PROFILE = Path("/etc/NetworkManager/system-connections/openstick-wifi.nmconnection")
PREVIOUS = Path("/root/openstick-wifi.previous")  # where wifi-client.sh keeps the network from before

GRACE = 90       # seconds without any connection before the hotspot starts
RETRY = 600      # seconds between tries of the usual Wi-Fi, and how long a visit to the page counts as use
POLL = 5

DNSMASQ_CONF = f"""interface=wlan0
except-interface=lo
bind-dynamic
no-resolv
no-hosts
dhcp-range=192.168.4.10,192.168.4.200,255.255.255.0,1h
dhcp-option=option:router,{IP}
dhcp-option=option:dns-server,{IP}
dhcp-leasefile={RUN}/leases
# Every name leads here, which is what makes phones and laptops open the page by themselves
address=/#/{IP}
"""


def log(text):
    print(text, flush=True)


def run(*command, timeout=30):
    """Output of a command, or nothing if it fails."""
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=timeout,
                              env={**os.environ, "LC_ALL": "C"}).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _read(path):
    try:
        return path.read_text().strip()
    except OSError:
        return ""


# What leads to the dongle

def wifi_state():
    """NetworkManager's number: 10 is unmanaged, 100 is connected."""
    number = run("nmcli", "-g", "GENERAL.STATE", "device", "show", "wlan0").split(" ")[0].strip()
    return int(number) if number.isdigit() else 0


def computer_on_usb():
    """A charger never gets as far as "configured". A TV or router may, but it sends nothing."""
    configured = any(_read(state) == "configured" for state in SYS.glob("udc/*/state"))
    return configured and _read(SYS / "net/usb0/statistics/rx_packets") not in ("", "0")


def sessions(ports, only_ip=None):
    """Whether someone is connected to one of these ports, at an address the dongle still has."""
    addresses = {only_ip} if only_ip else set(re.findall(r"inet ([\d.]+)/", run("ip", "-4", "-o", "addr"))) - {"127.0.0.1"}
    for line in run("ss", "-Htn", "state", "established").splitlines():
        fields = line.split()
        if len(fields) < 4:
            continue
        address, _, port = fields[2].rpartition(":")
        address = address.strip("[]").removeprefix("::ffff:").partition("%")[0]
        if port in ports and address in addresses:
            return True
    return False


def reachable():
    return wifi_state() == 100 or computer_on_usb() or sessions({"22"})


def permanent_hotspot():
    return run("systemctl", "is-active", "hostapd.service").strip() == "active"


def someone_joined():
    """Whether a device is on the hotspot. Without an answer from hostapd, assume so."""
    answer = run("hostapd_cli", "-i", "wlan0", "all_sta")
    return "Failed" in answer or bool(re.search(r"^([0-9a-f]{2}:){5}[0-9a-f]{2}$", answer, re.M))


def nearby_networks():
    rows = run("nmcli", "-t", "-f", "SSID", "device", "wifi", "list", "ifname", "wlan0", "--rescan", "yes").splitlines()
    names = [re.sub(r"\\([:\\])", r"\1", row) for row in rows]
    return list(dict.fromkeys(name for name in names if name.strip()))


# The page

STYLE = """body{font:17px/1.5 system-ui,sans-serif;max-width:30rem;margin:0 auto;padding:1.5rem;background:#fff;color:#1c2321}
h1{font-size:1.5rem}h2{font-size:1.15rem;margin-top:2rem}a.button,button{display:block;box-sizing:border-box;width:100%;
padding:.8rem;border:0;border-radius:.5rem;background:#0b6e4f;color:#fff;font:inherit;text-align:center;text-decoration:none}
input{box-sizing:border-box;width:100%;padding:.7rem;margin:.2rem 0 .8rem;font:inherit}code{font-size:.95em}
.problem{padding:.7rem;border-left:4px solid #b3261e}
@media(prefers-color-scheme:dark){body{background:#141a18;color:#e4eae7}}"""


def document(body):
    return (f'<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f"<title>OpenStick</title><style>{STYLE}</style>{body}</html>")


def main_page(token, networks, problem=""):
    parts = ["<h1>Your OpenStick</h1>"]
    if problem:
        parts.append(f'<p class="problem">{html.escape(problem)}</p>')
    password = _read(DESKTOP_PASSWORD)
    if password and Path(NOVNC).is_dir():
        link = f"http://{IP}:6080/vnc.html?autoconnect=true&resize=scale#password={password}"
        parts.append(f'<p><a class="button" href="{html.escape(link)}">Open the desktop</a></p>'
                     "<p>It has a terminal and a file manager. The first start takes a few seconds.</p>")
    else:
        parts.append("<p>The desktop is not installed on this stick. Use SSH.</p>")
    options = "".join(f'<option value="{html.escape(name)}">' for name in networks)
    parts.append(
        f"<h2>With SSH</h2><p><code>ssh user@{IP}</code></p>"
        "<h2>Join a Wi-Fi network</h2><p>This hotspot then turns off. If joining does not work, it comes back within "
        "a few minutes.</p>"
        f'<form method="post" action="/wifi"><input type="hidden" name="token" value="{token}">'
        '<label>Name <input name="ssid" list="networks" required autocapitalize="off" autocomplete="off" spellcheck="false">'
        f'</label><datalist id="networks">{options}</datalist>'
        '<label>Password <input name="password" type="password" autocomplete="off"></label>'
        "<button>Join</button></form>"
        f"<p>If this window closes, open <code>http://{IP}</code> in a browser.</p>")
    return document("".join(parts))


def check_network(ssid, password):
    """What is wrong with a network typed on the page, or nothing."""
    if any(ord(c) < 32 or ord(c) == 127 for c in ssid + password):
        return "Names and passwords cannot have line breaks or tabs in them."
    if not 1 <= len(ssid.encode("utf-8", "replace")) <= 32:
        return "A Wi-Fi name has 1 to 32 characters."
    if password and not 8 <= len(password) <= 63:
        return "A Wi-Fi password has 8 to 63 characters."
    return ""


class Page:
    """The web page of the hotspot. `wanted` becomes the network that someone asked to join."""

    def __init__(self, networks=(), problem=""):
        self.networks, self.problem = networks, problem
        self.token = secrets.token_hex(16)
        self.wanted = None
        self.visited = None
        self.server = self.viewer = None

    def start(self, address=(IP, 80)):
        page = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 15

            def log_message(self, *_):
                pass

            def reply(self, code, text="", **headers):
                data = text.encode("utf-8")
                self.send_response(code)
                for name, value in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)),
                                    "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
                                    "X-Frame-Options": "DENY", **headers}.items():
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(data)

            def ours(self):
                return self.headers.get("Host", "").partition(":")[0] == IP

            def do_GET(self):
                if not self.ours() or self.path.partition("?")[0] != "/":
                    # Also the pages that phones and laptops ask for to see if there is internet
                    return self.reply(302, Location=f"http://{IP}/")
                page.visited = time.monotonic()
                self.reply(200, main_page(page.token, page.networks, page.problem))

            do_HEAD = do_GET

            def do_POST(self):
                length = self.headers.get("Content-Length", "")
                if not self.ours() or self.path != "/wifi" or not length.isdigit() or int(length) > 4096:
                    return self.reply(400, document("<p>That did not work.</p>"))
                fields = parse_qs(self.rfile.read(int(length)).decode("utf-8", "replace"), keep_blank_values=True)
                token, ssid, password = (fields.get(name, [""])[0] for name in ("token", "ssid", "password"))
                # Another web site cannot know the token, so it cannot send this form
                if not hmac.compare_digest(token.encode(), page.token.encode()):
                    return self.reply(403, document(f'<p>This page was out of date. <a href="http://{IP}/">Try again</a></p>'))
                problem = check_network(ssid, password)
                if problem:
                    return self.reply(400, main_page(page.token, page.networks, problem))
                self.reply(200, document(
                    f"<h1>Joining {html.escape(ssid)}</h1><p>This hotspot turns off now. If joining does not work, it comes "
                    "back within a few minutes, and this page says why.</p>"))
                page.wanted = (ssid, password)

        # The hotspot is of use without the page too: SSH still works
        try:
            self.server = ThreadingHTTPServer(address, Handler)
            self.server.daemon_threads = True
            threading.Thread(target=self.server.serve_forever, daemon=True).start()
        except OSError as error:
            log(f"The page did not start: {error}")
        if _read(DESKTOP_PASSWORD) and Path(NOVNC).is_dir():
            # The desktop itself starts when a viewer connects
            try:
                self.viewer = subprocess.Popen(["websockify", "--web", NOVNC, f"{IP}:6080", "127.0.0.1:5901"],
                                               user="user", group="user", extra_groups=[],
                                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, LookupError) as error:
                log(f"The desktop's page did not start: {error}")

    def in_use(self):
        visited = self.visited is not None and time.monotonic() - self.visited < RETRY
        # A connection stays open for hours after its laptop has gone, so ask who is there too
        return visited or (sessions({"22", "6080"}, IP) and someone_joined())

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
        end(self.viewer)


def end(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


# The hotspot

class Hotspot:
    def __init__(self):
        self.processes = []

    def start(self):
        """Take the radio from NetworkManager until stop() or the next restart. False if it does not work."""
        RUN.mkdir(mode=0o755, exist_ok=True)
        (RUN / "dnsmasq.conf").write_text(DNSMASQ_CONF)
        run("nmcli", "device", "set", "wlan0", "managed", "no")
        time.sleep(2)
        run("ip", "addr", "flush", "dev", "wlan0")
        self.processes = [subprocess.Popen(["hostapd", HOSTAPD_CONF], stdout=subprocess.DEVNULL)]
        for _ in range(20):
            time.sleep(1)
            if self.processes[0].poll() is not None:
                return False
            if _read(SYS / "net/wlan0/operstate") == "up":
                break
        else:
            return False
        run("ip", "addr", "add", f"{IP}/24", "broadcast", "+", "dev", "wlan0")
        self.processes.append(subprocess.Popen(["dnsmasq", "--keep-in-foreground", f"--conf-file={RUN}/dnsmasq.conf"]))
        time.sleep(1)
        return self.running()

    def running(self):
        return all(process.poll() is None for process in self.processes)

    def stop(self):
        for process in reversed(self.processes):
            end(process)
        self.processes = []
        give_back_radio()


def give_back_radio():
    run("ip", "addr", "flush", "dev", "wlan0")
    run("nmcli", "device", "set", "wlan0", "managed", "yes")


def join(ssid, password):
    """Join another network with the script of the setup. Returns what went wrong, or nothing."""
    log("Joining the network that was chosen on the page")
    script = subprocess.Popen(["sh", str(LIB / "wifi-client.sh")], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True,
                              env={**os.environ, "OPENSTICK_RESCUE": "1", "OPENSTICK_SSID": ssid,
                                   "OPENSTICK_WIFI_PASSWORD": password})
    try:
        errors = script.communicate(timeout=600)[1]
    except BaseException as error:  # also when this service is stopped
        # Ask instead of kill: the script then puts the network from before back
        os.killpg(script.pid, signal.SIGTERM)
        try:
            script.communicate(timeout=45)
        except subprocess.TimeoutExpired:
            os.killpg(script.pid, signal.SIGKILL)
        if not isinstance(error, subprocess.TimeoutExpired):
            raise
        return f"Joining '{ssid}' took too long."
    if script.returncode == 0:
        return ""
    reasons = [line[4:] for line in errors.splitlines() if line.startswith("[-] ")]
    return reasons[-1] if reasons else f"Could not join '{ssid}'."


def serve(networks, problem, go_on):
    """Show the page for as long as go_on(page) says. Returns the network to join, or None."""
    page = Page(networks, problem)
    try:
        page.start()
        while page.wanted is None and go_on(page):
            time.sleep(1 if page.visited else POLL)
        if page.wanted:
            time.sleep(2)  # the answer still has to reach the phone
    finally:
        page.stop()
    return page.wanted


def rescue(problem):
    """One round of the hotspot: until someone picks a network, or it is time to try the usual one."""
    networks = nearby_networks()
    hotspot = Hotspot()
    try:
        if not hotspot.start():
            log("The hotspot did not start")
            return None
        log("The hotspot is on")
        started = time.monotonic()
        return serve(networks, problem, lambda page: hotspot.running() and (
            time.monotonic() - started < RETRY or page.in_use()))
    finally:
        hotspot.stop()
        log("The hotspot is off")


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # so that every "finally" runs
    if PREVIOUS.is_file():
        # The power went while joining another network. The one from before is the one that worked
        shutil.move(PREVIOUS, PROFILE)
        run("nmcli", "connection", "load", str(PROFILE))
    if not permanent_hotspot() and wifi_state() == 10:
        give_back_radio()  # left over from a crash
    problem, alone_since = "", None
    while True:
        wanted = None
        if permanent_hotspot():
            wanted = serve([], problem, lambda _: permanent_hotspot())
            alone_since = None
        elif reachable():
            problem, alone_since = "", None
        elif alone_since is None:
            alone_since = time.monotonic()
        elif time.monotonic() - alone_since >= GRACE:
            wanted = rescue(problem)
            alone_since = None
        if wanted:
            problem = join(*wanted)
            if problem:
                log("Joining did not work")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
