"""
Start the optional on-dongle setup (Wi-Fi, desktop, USB drive) from the installer.
The work itself is done by scripts/dongle/; this only prepares SSH and launches it.
"""

import getpass
import io
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Set

from openstick import network, style

USB_IP = "192.168.5.1"


def _available(project_root: Path) -> bool:
    """The scripts that run on the dongle are included, and this computer has an SSH client."""
    return (project_root / "scripts" / "dongle" / "setup-on-dongle.sh").is_file() and bool(shutil.which("ssh"))


def _host_keys(output: str) -> Set[str]:
    """'type key' pairs from ssh-keyscan or ssh-keygen -F output."""
    keys = set()
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 3 and not line.startswith("#"):
            keys.add(f"{parts[1]} {parts[2]}")
    return keys


def _run(cmd: List[str]) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=20).stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def saved_host_key_is_stale(ip: str) -> bool:
    """True if this computer has saved an SSH identity for ip and the dongle now shows another one."""
    saved = _host_keys(_run(["ssh-keygen", "-F", ip]))
    if not saved:
        return False
    current = _host_keys(_run(["ssh-keyscan", "-T", "5", ip]))
    return bool(current) and not saved & current


def _reachable(ip: str) -> bool:
    try:
        with socket.create_connection((ip, 22), timeout=3):
            return True
    except OSError:
        return False


def _confirm(question: str, default: bool) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        reply = input(f"{question} [{hint}]: ").strip().lower()
        if not reply:
            return default
        if reply[0] in "yn":
            return reply[0] == "y"
        print("  Please answer y or n.")


def _confirm_or_no(question: str) -> bool:
    try:
        return _confirm(question, False)
    except (EOFError, KeyboardInterrupt):
        print()
        return False


EXTRAS = (
    ("tools", "Basic tools: htop, tmux, git, curl, nano, rsync"),
    ("updates", "Automatic security updates"),
    ("samba", "Shared folder for your network (Samba)"),
    ("tailscale", "Tailscale: reach the dongle from anywhere (needs an account)"),
    ("browser", "Light web browser for the desktop (NetSurf)"),
)


@dataclass
class SetupAnswers:
    """What to set up after flashing. Passwords stay in memory and out of repr()."""
    ssid: Optional[str] = None
    wifi_password: str = field(default="", repr=False)
    rescue_ssid: Optional[str] = None
    rescue_password: str = field(default="", repr=False)
    desktop: bool = False
    drive: bool = False
    drive_name: str = "OPENSTICK"
    share: bool = False
    login_password: Optional[str] = field(default=None, repr=False)
    extras: List[str] = field(default_factory=list)
    samba_password: str = field(default="", repr=False)

    def to_lines(self) -> str:
        """name=value lines read by setup-on-dongle.sh --answers."""
        lines = []
        if self.ssid:
            lines += [f"ssid={self.ssid}", f"wifi_password={self.wifi_password}"]
        if self.rescue_ssid:
            lines += [f"rescue_ssid={self.rescue_ssid}", f"rescue_password={self.rescue_password}"]
        if self.login_password:
            lines.append(f"login_password={self.login_password}")
        # The drive is only asked about together with the desktop. Without it, it stays as it is.
        for name in ("desktop", "drive", "share") if self.desktop else ("desktop", "share"):
            lines.append(f"{name}={'y' if getattr(self, name) else 'n'}")
        if self.extras:
            lines.append("extras=" + " ".join(self.extras))
        if "samba" in self.extras:
            lines.append(f"samba_password={self.samba_password}")
        if self.drive:
            lines.append(f"drive_name={self.drive_name}")
        lines.append("end=1")
        return "\n".join(lines) + "\n"


def _unique(names: List[str]) -> List[str]:
    return list(dict.fromkeys(n for n in names if n.strip()))


def _run_utf8(command: str) -> str:
    """Output of a Windows command with every character intact, which the usual code page would lose."""
    try:
        # CREATE_NO_WINDOW gives it a console of its own, so the code page here does not change
        res = subprocess.run(f"cmd /d /c chcp 65001 >nul & {command}", capture_output=True, timeout=20,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return res.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
    except (OSError, subprocess.SubprocessError):
        return ""


def list_wifi_names() -> List[str]:
    """Wi-Fi names to choose from: nearby ones if the system allows it, else ones this PC knows."""
    if sys.platform != "win32":
        rows = _run(["nmcli", "-t", "-f", "SSID", "device", "wifi", "list"]).splitlines()
        return _unique([re.sub(r"\\([:\\])", r"\1", row) for row in rows])
    nearby = re.findall(r"^SSID \d+ : (.+?)\s*$", _run_utf8("netsh wlan show networks"), re.M)
    if nearby:
        return _unique(nearby)
    # Windows only lists nearby networks when Location is on. Saved names need no permission.
    # The label before the colon is translated, so match the layout instead.
    saved = re.findall(r"^ {4}\S.*?\s: (.+?)\s*$", _run_utf8("netsh wlan show profiles"), re.M)
    connected = _run_utf8("powershell -NoProfile -Command (Get-NetConnectionProfile).Name").splitlines()
    return _unique([n.strip() for n in connected if n.strip() in saved] + saved)


def _ask_ssid() -> str:
    names = list_wifi_names()[:20]
    if names:
        print("  Which Wi-Fi network? (the dongle needs 2.4 GHz)")
        for number, name in enumerate(names, 1):
            print(f"  {number:3}) {name}")
        print("    0) Another name")
        while True:
            choice = input("  Number: ").strip()
            if choice.isdecimal() and int(choice) <= len(names):
                break
            print("  Type a number from the list.")
        if int(choice):
            return names[int(choice) - 1]
    while True:
        ssid = input("  Wi-Fi name (SSID): ")
        if 1 <= len(ssid.encode("utf-8")) <= 32:
            return ssid
        print("  A Wi-Fi name has 1 to 32 characters.")


def _ask_wifi(answers: SetupAnswers) -> None:
    ssid = _ask_ssid()
    while True:
        password = getpass.getpass("  Wi-Fi password (hidden, Enter if there is none): ")
        if not password or 8 <= len(password) <= 63:
            break
        print("  A Wi-Fi password has 8 to 63 characters.")
    answers.ssid, answers.wifi_password = ssid, password


def _ask_rescue(answers: SetupAnswers) -> None:
    while True:
        name = input("  Name for the hotspot [OpenStick]: ").strip() or "OpenStick"
        if not re.fullmatch(r"[ -~]{1,32}", name):
            print("  1 to 32 plain letters, numbers and signs.")
        elif name == answers.ssid:
            print("  Your own Wi-Fi has that name. Choose another one.")
        else:
            break
    while True:
        password = _ask_new_password("Password for the hotspot, 8 or more characters")
        if not re.fullmatch(r"[!-~][ -~]{6,61}[!-~]", password):
            print("  8 to 63 plain letters, numbers and signs, no space at the start or end.")
        elif password == "openstick":
            print("  Everyone knows that one. Choose another.")
        else:
            break
    answers.rescue_ssid, answers.rescue_password = name, password


def _ask_drive_name() -> str:
    while True:
        name = input("  Name for the USB drive [OPENSTICK]: ").strip().upper()
        if not name:
            return "OPENSTICK"
        if re.fullmatch(r"[A-Z0-9 _-]{1,11}", name):
            return name
        print("  Up to 11 letters, numbers, spaces, - or _.")


def _ask_extras(desktop: bool) -> List[str]:
    offered = [(key, text) for key, text in EXTRAS if desktop or key != "browser"]
    print("Extras:")
    for number, (_, text) in enumerate(offered, 1):
        print(f"  {number}) {text}")
    while True:
        words = (input("Numbers with spaces between, 0 for none [1]: ").replace(",", " ").strip() or "1").split()
        if all(w.isdecimal() and int(w) <= len(offered) for w in words):
            chosen = {int(w) for w in words}
            return [key for number, (key, _) in enumerate(offered, 1) if number in chosen]
        print("  Type numbers from the list.")


def _ask_new_password(label: str) -> str:
    while True:
        password = getpass.getpass(f"  {label} (hidden): ")
        if not password:
            print("  Type a password.")
        elif password != getpass.getpass("  Same password again: "):
            print("  They are not the same. Try again.")
        else:
            return password


def collect_answers(project_root: Path) -> Optional[SetupAnswers]:
    """Ask everything first, so nothing needs an answer afterwards. None means no setup."""
    if not _available(project_root):
        print("[!] No SSH client found, or scripts/dongle/ is missing,")
        print("    so nothing is set up after flashing.")
        print("    The stick then keeps the SSH keys")
        print("    that come with the image, which are public.")
        return None
    print("\n" + style.title("What should be set up on the dongle? Press Enter for the default."))
    answers = SetupAnswers()
    try:
        if _confirm("Join your Wi-Fi network? (turns the dongle's own hotspot off)", True):
            _ask_wifi(answers)
        print("When the dongle has power but no computer and no Wi-Fi, it can start its own")
        print("hotspot. Whoever joins it gets a page with the dongle's desktop.")
        if _confirm("Set up this hotspot?", True):
            _ask_rescue(answers)
        # Without Wi-Fi the dongle needs a SIM with data to download the desktop
        if _confirm("Install the light desktop, viewed in this computer's browser?", True):
            answers.desktop = True
            answers.drive = _confirm('Show a small USB drive with "Open Desktop" on it?', True)
            if answers.drive:
                answers.drive_name = _ask_drive_name()
        answers.extras = _ask_extras(answers.desktop)
        if "samba" in answers.extras:
            answers.samba_password = _ask_new_password("Password for the shared folder")
        print("Should this computer get its internet from the dongle over USB (4G or Wi-Fi)?")
        print("With yes, this computer may stop using its own Wi-Fi")
        print("while the dongle is plugged in.")
        answers.share = _confirm("Use the dongle for this computer's internet?", False)
        if _confirm("Change the dongle's login password? (default is 1)", True):
            answers.login_password = _ask_new_password("New login password")
        else:
            print("  [!] If it is still 1, anyone on the same network can log in to the dongle.")
    except (EOFError, KeyboardInterrupt):
        print("\nAborted. Nothing was changed.")
        sys.exit(1)
    return answers


def _scripts_archive(project_root: Path) -> bytes:
    data = io.BytesIO()
    folder = project_root / "scripts" / "dongle"
    with tarfile.open(fileobj=data, mode="w") as tar:
        for path in sorted(folder.rglob("*")):
            name = path.relative_to(folder).as_posix()
            if not path.is_file():
                tar.add(path, arcname=name, recursive=False)
                continue
            content = path.read_bytes()
            if path.suffix != ".png":
                # A Windows editor can save CRLF, which breaks the scripts on the dongle
                content = content.replace(b"\r\n", b"\n")
            info = tar.gettarinfo(path, arcname=name)
            info.size = len(content)
            tar.addfile(info, io.BytesIO(content))
    return data.getvalue()


BUSY = 75


def _run_on_dongle(project_root: Path, ip: str, script: str, data: bytes = b"", just_flashed: bool = False) -> int:
    """Copy scripts/dongle to the dongle and run one of them there as root. Returns its exit code."""
    login = f"{network.DEFAULT_SSH_USER}@{ip}"
    ssh = ["ssh", "-o", "LogLevel=ERROR", "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15"]
    if just_flashed:
        # No identity worth checking yet
        ssh += ["-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null"]
    else:
        ssh += ["-o", "StrictHostKeyChecking=accept-new"]
    env = dict(os.environ)
    askpass = network._write_askpass_script(network.DEFAULT_SSH_PASSWORD)
    auto = dict(env, SSH_ASKPASS=askpass, SSH_ASKPASS_REQUIRE="force", DISPLAY=":0")
    folder, lock = "openstick-setup", "/run/openstick-setup.lock"
    try:
        try:
            # Right after a flash the password is known, but the first start can be slow
            for attempt in range(5 if just_flashed else 1):
                if attempt:
                    time.sleep(5)
                automatic = subprocess.run(ssh + ["-o", "NumberOfPasswordPrompts=1", login, "true"], env=auto,
                                           stdin=subprocess.DEVNULL, capture_output=True, timeout=45).returncode == 0
                if automatic:
                    break
        except subprocess.TimeoutExpired:
            automatic = False
        if automatic:
            env = auto
        else:
            print("The dongle's login password is asked for twice.")
        # Do not replace the scripts of a run that is still busy after a lost connection
        free = f"{{ [ ! -e {lock} ] || flock -n {lock} true || exit {BUSY}; }}"
        copied = subprocess.run(
            ssh + [login, f"{free} && rm -rf {folder} && mkdir {folder} && tar x -m -C {folder}"],
            input=_scripts_archive(project_root), env=env, timeout=180,
        )
        if copied.returncode == BUSY:
            print("[-] A setup or reset is still running on the dongle.", file=sys.stderr)
            print("    Try again in a few minutes.", file=sys.stderr)
        if copied.returncode != 0:
            return copied.returncode
        try:
            return subprocess.run(ssh + [login, f"sudo sh {folder}/detached.sh {script}"], input=data, env=env,
                                  timeout=3600).returncode
        except KeyboardInterrupt:
            print("\n[!] The dongle carries on by itself. Leave it plugged in for 15 minutes before")
            print("    you unplug it or start this again.")
            sys.exit(130)
    except (OSError, subprocess.TimeoutExpired):
        return 1
    finally:
        os.remove(askpass)


def apply_answers(project_root: Path, answers: SetupAnswers, just_flashed: bool = True) -> bool:
    """Carry out the answers on the dongle without asking anything more."""
    # Only over USB: the answers hold passwords, and that is certainly the dongle in this computer
    ip = USB_IP
    later = "run.bat --setup" if sys.platform == "win32" else "./run.sh --setup"
    if not _wait_reachable(ip):
        print(f"[-] The dongle does not answer over USB. Plug it in again and run: {later}", file=sys.stderr)
        return False
    print("\n[*] Setting up the dongle." + (" The desktop takes several minutes." if answers.desktop else ""))
    code = _run_on_dongle(project_root, ip, f"setup-on-dongle.sh --answers {int(time.time())}",
                          answers.to_lines().encode("utf-8"), just_flashed)
    if just_flashed or code in (3, 5):
        _run(["ssh-keygen", "-R", ip])
    # 3: done, with a new SSH identity. 5: a new identity, but something failed
    if code in (0, 3):
        print("[+] The dongle is set up. If ssh asks whether to trust it, answer yes.")
        return True
    print(f"[-] The setup did not finish. To try it again: {later}", file=sys.stderr)
    return False


def _wait_reachable(ip: str, timeout: int = 90) -> bool:
    """Wait for a dongle that is still starting or whose USB connection is restarting."""
    if _reachable(ip):
        return True
    print("[*] Waiting for the dongle to answer", end="", flush=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        print(".", end="", flush=True)
        time.sleep(2)
        if _reachable(ip):
            print()
            return True
    print()
    return False


def _ready(project_root: Path) -> bool:
    """Check that a dongle running Linux is connected over USB and is the one we know."""
    if not _available(project_root):
        print("[-] This needs scripts/dongle/ (use a git clone) and an SSH client.", file=sys.stderr)
        return False
    if not _wait_reachable(USB_IP):
        print(f"[-] The dongle does not answer on {USB_IP}. Unplug it, plug it in again and retry.", file=sys.stderr)
        return False
    if saved_host_key_is_stale(USB_IP):
        print(f"[!] The device at {USB_IP} has a different SSH identity than last time.")
        print("    That is normal if you flashed the dongle since then,")
        print("    and a warning sign if you did not.")
        if not _confirm_or_no("Did you flash it since then?"):
            return False
        _run(["ssh-keygen", "-R", USB_IP])
        print("[+] Forgot the dongle's old SSH identity on this computer.")
    return True


def run_setup(project_root: Path) -> bool:
    """Set up a connected dongle that already runs Linux, with the same questions as before a flash."""
    if not _ready(project_root):
        return False
    answers = collect_answers(project_root)
    return bool(answers) and apply_answers(project_root, answers, just_flashed=False)


def run_reset(project_root: Path) -> bool:
    """Undo the setup, so the dongle is as it was right after flashing."""
    if not _ready(project_root):
        return False
    print("This removes the desktop, extras, the USB drive and saved Wi-Fi networks")
    print("from the dongle, turns its hotspot back on and sets the login password")
    print("to 1. Your own files stay.")
    if not _confirm_or_no("Reset the dongle?"):
        return False
    if _run_on_dongle(project_root, USB_IP, "reset-on-dongle.sh --yes") != 0:
        print("[-] The reset did not finish. Run it again.", file=sys.stderr)
        return False
    time.sleep(6)  # the USB connection drops about 2 seconds after the script ends
    if _wait_reachable(USB_IP):
        print("[+] The dongle is back. To set it up again, use --setup.")
    return True
