"""Tests for the shell scripts in scripts/dongle/, run against stub commands in a fake root.

No original script is ever run: each is copied to a temporary folder with /etc, /var, /root, /run
and the other system prefixes rewritten. PATH holds the stubs and a few harmless tools only.
"""

import gzip
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts" / "dongle"
SYSTEM_PATH = re.compile(r"(?<![\w.$}/])/(?=(?:etc|var|root|run|usr|home|boot|opt|srv|sys|lib|dev/net)\b)")
TOOLS = ("sh mktemp rmdir cat sed awk grep od tr cut sort head tail mkdir rm mv cp chmod touch dirname wc "
         "zcat gzip timeout setsid flock").split()


def _find_sh():
    found = shutil.which("sh")
    if found or os.name != "nt" or not shutil.which("git"):
        return found
    candidate = Path(shutil.which("git")).resolve().parents[1] / "usr" / "bin" / "sh.exe"
    return str(candidate) if candidate.is_file() else None


SH = _find_sh()

# Body of each stub, run after it has logged its arguments. @ROOT@ and @STATE@ are filled in.
STUBS = {
    "id": "echo 0",
    "dpkg": "",
    "apt-mark": "",
    "systemd-run": "",
    "networkctl": "",
    "ssh-keygen": '[ "$2" != -f ] || echo new > "$3/etc/ssh/ssh_host_rsa_key"',
    "systemd-machine-id-setup": "",
    "sync": "",
    "sleep": "",
    "ss": "",
    "ssh": "exit 97",
    "install": 'for last; do :; done; case $last in @ROOT@/*) mkdir -p "$last" ;; esac',
    "date": 'case " $* " in *" -s "*) exit 0 ;; esac\necho 1000000',
    "ping": 'exit "${PING_EXIT:-0}"',
    "modprobe": 'exit "${MODPROBE_EXIT:-0}"',
    "ip": 'case "$*" in *"route show"*) echo "10.1.2.0/24 proto kernel" ;; *"addr show"*) echo "wlan0 UP 10.1.2.3/24" ;; esac',
    "chpasswd": 'cat >> @STATE@/chpasswd.stdin\nexit "${CHPASSWD_EXIT:-0}"',
    "smbpasswd": "cat >> @STATE@/smbpasswd.stdin",
    "tailscale": "",
    "systemctl": r'''case " $* " in
    *" is-active "*) case " $ACTIVE " in *" ${3:-${2:-}} "*) exit 0 ;; esac; exit 1 ;;
    *" is-enabled "*) case " $ENABLED " in *" ${3:-${2:-}} "*) exit 0 ;; esac; exit 1 ;;
esac''',
    "dpkg-query": r'''for package; do :; done
case " $NOT_INSTALLED " in " all "|*" $package "*) printf 'un ' ;; *) printf 'ii ' ;; esac''',
    "apt-get": r'''sim=n action= names=
for a; do
    case $a in
        -s) sim=y ;;
        update|install|purge|autoremove) action=$a ;;
        *) [ -z "$action" ] || names="$names $a" ;;
    esac
done
if [ "$sim" = y ]; then
    if [ "$action" = autoremove ]; then for p in $APT_UNUSED; do echo "Remv $p [1]"; done
    else for p in $names; do echo "Purg ${p%%:*} [1]"; done; for p in $APT_TAKES; do echo "Remv $p [1]"; done; fi
    exit 0
fi
printf 'dlstatus:1:50.0:x\npmstatus:pkg:arm64:60.0:x\n' >&3
for fail in $FAIL_APT; do
    case $fail in
        "$action") echo "E: stub failure"; exit 100 ;;
        "$action":*) case " $names " in *" ${fail#*:} "*) echo "E: stub failure"; exit 100 ;; esac ;;
    esac
done''',
    "curl": r'''out= url=
while [ "$#" -gt 0 ]; do case $1 in -o) out=$2; shift ;; http*) url=$1 ;; esac; shift; done
echo "deb stub" > "$out"
case $url in *"${CURL_FAIL:-no-such-url}") exit 18 ;; esac''',
    "nmcli": r'''file=@ROOT@/etc/NetworkManager/system-connections/openstick-wifi.nmconnection
case "$*" in
    *"GENERAL.STATE"*) echo "30 (disconnected)" ;;
    *"SECURITY,SSID"*) [ ! -f @STATE@/scan ] || cat @STATE@/scan ;;
    "-g NAME connection show") echo hotspot ;;
    *"UUID,TYPE,NAME"*) printf 'u1:802-11-wireless:hotspot\nu2:802-11-wireless:Cafe\nu3:802-3-ethernet:Wired\n' ;;
    "connection up openstick-wifi")
        if grep -q '^psk=wrong' "$file"; then echo "Error: Secrets were required, but not provided." >&2; exit 4; fi ;;
    "connection delete openstick-wifi") rm -f "$file" ;;
esac''',
}

# Replaces a script that another one calls, when only the call matters.
FAKE_SCRIPT = 'printf \'%s\\037%s\\036\' {name} "$*" >> {calls}\nexit "${{{var}:-0}}"\n'


@unittest.skipUnless(SH, "no sh on this system")
class ScriptCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="dongle-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        if " " in base.as_posix():
            self.skipTest("temporary folder has a space in its path")
        self.root, self.state, self.bin, self.work = (base / n for n in ("root", "state", "bin", "work"))
        for folder in (self.root, self.state, self.bin, self.work / "desktop"):
            folder.mkdir(parents=True)
        for folder in ("etc/ssh", "etc/apt/apt.conf.d", "etc/apt/sources.list.d", "etc/samba", "etc/default",
                       "etc/NetworkManager/system-connections", "etc/NetworkManager/dnsmasq-shared.d",
                       "etc/NetworkManager/conf.d", "etc/systemd/system", "etc/systemd/network", "etc/dnsmasq.d",
                       "var/log/apt", "var/lib", "root", "run", "usr/share/keyrings", "home/user", "dev/net"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        self.env = dict.fromkeys(("ENABLED", "ACTIVE", "NOT_INSTALLED", "APT_UNUSED", "APT_TAKES", "FAIL_APT"), "")
        for name, body in STUBS.items():
            self.stub(name, body)
        for source in (*SCRIPTS.glob("*.sh"), SCRIPTS / "desktop" / "setup.sh", SCRIPTS / "rescue" / "setup.sh",
                       SCRIPTS / "desktop" / "openstick-wallpaper"):
            text = source.read_text(encoding="utf-8")
            text = SYSTEM_PATH.sub(lambda _: self.root.as_posix() + "/", text)
            # Never run a copy that could still reach the real system
            left = re.search(r"(?<![\w.])/(etc|var|root|run)\b", text.replace(self.root.as_posix(), "FAKE"))
            self.assertIsNone(left, f"{source.name}: a system path was not rewritten")
            self._write(self.work / source.relative_to(SCRIPTS), text)
        if os.name != "nt":
            tools = base / "tools"
            tools.mkdir()
            for name in TOOLS:
                if name == "sed" and sys.platform == "darwin":
                    # The dongle has GNU sed. The one on macOS wants a backup suffix after -i
                    self._write(tools / name, '#!/bin/sh\nif [ "$1" = -i ]; then shift; set -- -i "" "$@"; fi\n'
                                              f'exec {shutil.which(name)} "$@"\n')
                elif shutil.which(name):
                    (tools / name).symlink_to(shutil.which(name))
            self.tools = tools.as_posix()
        else:
            self.tools = "/usr/bin"  # Git's own tools only

    @staticmethod
    def _write(path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        path.chmod(0o755)

    def stub(self, name, body, path=None):
        # One write for each call, so that commands in a pipeline cannot mix up their lines
        log = (f'_us=$(printf "\\037"); _rs=$(printf "\\036"); _c={name}; for a; do _c="$_c$_us$a"; done\n'
               f'printf %s "$_c$_rs" >> {self.state.as_posix()}/calls\n')
        body = body.replace("@ROOT@", self.root.as_posix()).replace("@STATE@", self.state.as_posix())
        self._write(path or self.bin / name, "#!/bin/sh\n" + log + body + "\n")

    def fake_script(self, name, var):
        calls = (self.state / "calls").as_posix()
        self._write(self.work / name, FAKE_SCRIPT.format(name=name, calls=calls, var=var))

    def put(self, path, text=""):
        self._write(self.root / path, text)

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def sh(self, args, stdin="", **env):
        self.env.update(env)
        self._write(self.state / "env", "".join(f"export {k}={shlex.quote(str(v))}\n" for k, v in self.env.items()))
        wrapper = 'PATH="$(cd "$1" && pwd):$2"; export PATH; . "$3"; shift 3; exec sh "$@"'
        clean = {k: v for k, v in os.environ.items() if not k.startswith("OPENSTICK_")}
        done = subprocess.run(
            [SH, "-c", wrapper, "_", self.bin.as_posix(), self.tools, (self.state / "env").as_posix(), *args],
            input=stdin.encode(), capture_output=True, env=clean, cwd=self.work, timeout=25)
        done.output = (done.stdout + done.stderr).decode("utf-8", "replace")
        return done

    def script(self, name, *args, stdin="", **env):
        return self.sh([(self.work / name).as_posix(), *args], stdin, **env)

    def calls(self, name=None):
        log = self.state / "calls"
        text = log.read_text(encoding="utf-8", errors="replace") if log.exists() else ""
        records = [r.split("\x1f") for r in text.split("\x1e") if r]
        return records if name is None else [r[1:] for r in records if r[0] == name]

    def installed(self):
        """Package lists of the real (not simulated) apt-get installs."""
        return [a[a.index("--no-install-recommends") + 1:] for a in self.calls("apt-get") if "install" in a]

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() if p.is_file() else None
                for p in self.root.rglob("*") if p.name != "openstick-setup.log"}


class TestAptProgress(ScriptCase):
    def apt(self, snippet, lines=None, **env):
        if lines is not None:
            self.stub("apt-get", "".join(f"echo {shlex.quote(line)} >&3\n" for line in lines) + 'exit "${APT_EXIT:-0}"')
        lib = (self.work / "apt-progress.sh").as_posix()
        return self.sh(["-c", f"apt_log={(self.state / 'apt.log').as_posix()}; . {lib}; {snippet}"], **env)

    def test_download_then_install_with_architecture_names(self):
        done = self.apt("apt_run install -y libfoo", lines=[
            "dlstatus:1:25.5:Retrieving", "dlstatus:2:75:Retrieving",
            "pmstatus:libfoo:arm64:42.8571:Unpacking", "pmstatus:libfoo:arm64:10:late", "pmstatus:bar:96.2:Configuring"])
        self.assertEqual(done.returncode, 0, done.output)
        download, install = [line for line in done.stdout.decode().split("\n") if "[" in line]
        self.assertRegex(download, r"Downloading .*25%.*75%")
        self.assertRegex(install, r"Installing .*42%.*96%.*100%")
        self.assertNotIn(" 10%", install)
        self.assertNotIn("Downloading", install)

    def test_failure_reaches_the_caller(self):
        done = self.apt("apt_run install -y x || echo caller=$?", lines=["pmstatus:x:40:y"], APT_EXIT=100)
        self.assertIn("caller=1", done.output)
        self.assertIn("apt-get install failed", done.output)
        self.assertNotIn("100%", done.output)
        # apt's own code comes out of the reader, and a stream cut short is a failure
        self.assertEqual(self.apt("echo exit:100 | apt_progress Installing").returncode, 100)
        self.assertEqual(self.apt("echo pmstatus:x:50:y | apt_progress Installing").returncode, 1)


class TestExtras(ScriptCase):
    def setUp(self):
        super().setUp()
        self.put("etc/samba/smb.conf", "[global]\n")
        self.put("etc/os-release", "VERSION_CODENAME=trixie\n")
        self.put("etc/default/tailscaled", 'FLAGS=""\n')
        self.source = self.root / "etc/apt/sources.list.d/openstick-tailscale.list"
        self.keyring = self.root / "usr/share/keyrings/tailscale-archive-keyring.gpg"

    def extras(self, *names, **env):
        return self.script("extras.sh", *names, **env)

    def test_each_extra_installs_its_packages(self):
        done = self.extras("tools", "updates", "samba", "browser", OPENSTICK_SAMBA_PASSWORD="pa ss\\word;1")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.installed(), [["htop", "tmux", "git", "curl", "nano", "rsync"],
                                            ["unattended-upgrades"], ["samba"], ["netsurf-gtk"]])
        self.assertTrue(all("Openstick::Setup=1" in a for a in self.calls("apt-get") if "install" in a))
        self.assertIn(["disable", "--now", "unattended-upgrades"], self.calls("systemctl"))
        self.assertIn('Unattended-Upgrade "1"', self.read("etc/apt/apt.conf.d/99openstick-updates"))
        self.assertIn("openstick-share.conf", self.read("etc/samba/smb.conf"))
        self.assertIn("192.168. 10.1.2.0/24", self.read("etc/samba/openstick-share.conf"))
        self.assertEqual((self.state / "smbpasswd.stdin").read_bytes(), b"pa ss\\word;1\n" * 2)
        self.assertNotIn("pa ss", done.output + repr(self.calls()))

    def test_unknown_and_failed_extras_are_reported_while_others_run(self):
        done = self.extras("tools", "bogus", "browser", FAIL_APT="install:htop")
        self.assertEqual(done.returncode, 1, done.output)
        self.assertIn("Unknown extra: bogus", done.output)
        self.assertIn("Not installed: tools bogus", done.output)
        self.assertEqual(self.installed()[-1], ["netsurf-gtk"])

    def test_absent_tailscale_is_installed(self):
        (self.bin / "tailscale").unlink()
        done = self.extras("tailscale", MODPROBE_EXIT=1)  # a kernel without a tunnel device
        self.assertEqual(done.returncode, 0, done.output)
        self.assertNotIn("already installed", done.output)
        self.assertEqual(self.installed(), [["ca-certificates", "curl"], ["tailscale"]])
        self.assertEqual(len(self.calls("curl")), 2)
        self.assertTrue(self.source.exists() and self.keyring.exists())
        self.assertIn("userspace-networking", self.read("etc/default/tailscaled"))
        self.assertIn(["disable", "--now", "tailscaled"], self.calls("systemctl"))
        self.assertIn("systemctl enable --now tailscaled && sudo tailscale up", done.output)

    def test_present_tailscale_is_left_alone(self):
        done = self.extras("tailscale")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertIn("already installed", done.output)
        self.assertEqual((self.installed(), self.calls("curl")), ([], []))
        self.assertEqual(self.calls("systemctl"), [])  # it may be signed in

    def test_failed_tailscale_install_removes_its_source(self):
        (self.bin / "tailscale").unlink()
        done = self.extras("tailscale", "browser", FAIL_APT="install:tailscale")
        self.assertEqual(done.returncode, 1, done.output)
        self.assertIn("Not installed: tailscale", done.output)
        self.assertFalse(self.source.exists() or self.keyring.exists())
        self.assertEqual(self.installed()[-1], ["netsurf-gtk"])

    def test_interrupted_source_download_leaves_no_source(self):
        (self.bin / "tailscale").unlink()
        done = self.extras("tailscale", CURL_FAIL=".tailscale-keyring.list")
        self.assertEqual(done.returncode, 1, done.output)
        self.assertFalse(self.source.exists(), "a partly downloaded package source was left behind")


class TestSetup(ScriptCase):
    def setUp(self):
        super().setUp()
        self.put("etc/ssh/openstick-own-host-keys")
        self.env["NOT_INSTALLED"] = "all"

    def test_packages_in_the_image_need_no_internet(self):
        self.fake_children()
        done = self.setup_dongle("desktop=y", "extras=tools", NOT_INSTALLED="", PING_EXIT=1)
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.calls("apt-get"), [])
        self.assertEqual(len(self.calls("desktop/setup.sh")), 1)

    def test_only_missing_packages_are_installed(self):
        self.fake_children()
        done = self.setup_dongle("desktop=y", "extras=tools browser", NOT_INSTALLED="netsurf-gtk")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.installed(), [["netsurf-gtk"]])

    def real_children(self):
        self.put("etc/samba/smb.conf", "[global]\n")

    def fake_children(self):
        for name, var in (("wifi-client.sh", "WIFI_EXIT"), ("extras.sh", "EXTRAS_EXIT"),
                          ("desktop/setup.sh", "DESKTOP_EXIT")):
            self.fake_script(name, var)

    def setup_dongle(self, *answers, end=True, **env):
        lines = list(answers) + (["end=1"] if end else [])
        return self.script("setup-on-dongle.sh", "--answers", stdin="".join(f"{a}\n" for a in lines), **env)

    def test_incomplete_answers_change_nothing(self):
        self.fake_children()
        (self.root / "etc/ssh/openstick-own-host-keys").unlink()
        before = self.snapshot()
        done = self.setup_dongle("ssid=Net", "login_password=Zq-made-up", "desktop=y", "extras=tools", end=False)
        self.assertEqual(done.returncode, 4, done.output)
        self.assertIn("Nothing was changed", done.output)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls(), [["id", "-u"]])

    def test_exit_codes_0_and_4(self):
        self.fake_children()
        done = self.setup_dongle()
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.calls("ssh-keygen"), [])
        self.assertEqual(len(self.calls("systemd-run")), 1)
        done = self.setup_dongle("extras=tools", EXTRAS_EXIT=1)
        self.assertEqual(done.returncode, 4, done.output)
        self.assertIn("Some extras were not installed", done.output)

    def test_background_updates_wait_for_the_setup(self):
        self.fake_children()
        timers = ["apt-daily-upgrade.timer", "fstrim.timer"]
        for code, answers in ((0, []), (4, ["extras=tools"]), (4, ["login_password=x"])):
            with self.subTest(answers=answers):
                (self.state / "calls").unlink(missing_ok=True)
                done = self.setup_dongle(*answers, ACTIVE=" ".join(timers), EXTRAS_EXIT=1, CHPASSWD_EXIT=1)
                self.assertEqual(done.returncode, code, done.output)
                calls = [c for c in self.calls("systemctl") if c[0] in ("stop", "start")]
                self.assertEqual((calls[0], calls[-1]), (["stop", *timers], ["start", *timers]))

    def test_exit_code_3_new_identity(self):
        self.fake_children()
        (self.root / "etc/ssh/openstick-own-host-keys").unlink()
        self.put("etc/ssh/ssh_host_rsa_key", "shared")
        done = self.setup_dongle()
        self.assertEqual(done.returncode, 3, done.output)
        self.assertEqual(self.read("etc/ssh/ssh_host_rsa_key"), "new\n")
        self.assertFalse((self.root / "etc/ssh/openstick-new-keys").exists())
        self.assertTrue((self.root / "etc/ssh/openstick-own-host-keys").exists())

    def test_failed_key_generation_keeps_the_old_keys(self):
        self.fake_children()
        self.stub("ssh-keygen", "exit 1")
        (self.root / "etc/ssh/openstick-own-host-keys").unlink()
        self.put("etc/ssh/ssh_host_rsa_key", "shared")
        self.assertNotEqual(self.setup_dongle().returncode, 0)
        self.assertEqual(self.read("etc/ssh/ssh_host_rsa_key"), "shared")
        self.assertFalse((self.root / "etc/ssh/openstick-own-host-keys").exists())

    def test_apt_sources_stay_on_this_debian(self):
        self.fake_children()
        self.put("etc/os-release", "VERSION_CODENAME=trixie\n")
        self.put("etc/apt/sources.list", "deb http://deb.debian.org/debian stable main\n"
                 "deb http://deb.debian.org/debian-security/ stable-security main\ndeb http://other.example/x stable main\n")
        self.setup_dongle("extras=tools")
        self.assertEqual([line.split()[2] for line in self.read("etc/apt/sources.list").splitlines()],
                         ["trixie", "trixie-security", "stable"])

    def test_exit_code_5_new_identity_and_a_problem(self):
        self.fake_children()
        (self.root / "etc/ssh/openstick-own-host-keys").unlink()
        done = self.setup_dongle("ssid=Net", WIFI_EXIT=1)
        self.assertEqual(done.returncode, 5, done.output)
        self.assertIn("Wi-Fi was not joined", done.output)

    def test_everything_chosen_is_one_download_and_install(self):
        self.real_children()
        self.fake_script("desktop/setup.sh", "DESKTOP_EXIT")
        done = self.setup_dongle("desktop=y", "extras=tools samba tailscale browser", "samba_password=x")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(len([a for a in self.calls("apt-get") if "update" in a]), 1)
        (packages,) = self.installed()
        self.assertTrue({"icewm", "novnc", "htop", "samba", "netsurf-gtk"} <= set(packages), packages)
        self.assertEqual(len(self.calls("desktop/setup.sh")), 1)
        self.assertTrue((self.root / "etc/samba/openstick-share.conf").exists())

    def test_new_tailscale_only_adds_its_own_source(self):
        self.put("etc/os-release", "VERSION_CODENAME=trixie\n")
        (self.bin / "tailscale").unlink()
        done = self.setup_dongle("extras=tools tailscale")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.installed(), [["htop", "tmux", "git", "curl", "nano", "rsync", "ca-certificates", "curl"],
                                            ["tailscale"]])
        updates = [a for a in self.calls("apt-get") if "update" in a]
        self.assertEqual(["Dir::Etc::sourceparts=-" in a for a in updates], [False, True])

    def test_one_bad_package_does_not_stop_the_other_parts(self):
        self.real_children()
        done = self.setup_dongle("extras=tools browser", FAIL_APT="install:htop")
        self.assertEqual(done.returncode, 4, done.output)
        self.assertIn("Not installed: tools", done.output)
        self.assertEqual(self.installed()[-1], ["netsurf-gtk"])

    def test_no_internet_installs_nothing(self):
        self.fake_children()
        self.put("usr/lib/apt/apt-helper", "#!/bin/sh\nexit 1\n")
        done = self.setup_dongle("desktop=y", "extras=tools", PING_EXIT=1)
        self.assertEqual(done.returncode, 4, done.output)
        self.assertIn("desktop was not installed", done.output)
        self.assertIn("Extras need internet", done.output)
        self.assertEqual(self.calls("apt-get"), [])

    def test_failed_chpasswd_stops_before_wifi(self):
        self.fake_children()
        done = self.setup_dongle("ssid=Net", "login_password=Zq-made-up", CHPASSWD_EXIT=1)
        self.assertEqual(done.returncode, 4, done.output)
        self.assertIn("was not changed", done.output)
        self.assertEqual(self.calls("wifi-client.sh"), [])
        self.assertEqual(self.calls("systemd-run"), [])
        self.assertNotIn("Zq-made-up", done.output)

    def test_unasked_drive_stays_as_it_was(self):
        self.fake_children()
        self.put("etc/systemd/system/openstick-usb-drive.service")
        self.put("etc/openstick-desktop/drive-name", "KEEPME\n")
        for enabled, wanted in (("openstick-usb-drive", "enable"), ("", "disable")):
            with self.subTest(wanted):
                (self.state / "calls").unlink(missing_ok=True)
                done = self.setup_dongle("desktop=n", ENABLED=enabled)
                self.assertEqual(done.returncode, 0, done.output)
                changes = [a for a in self.calls("systemctl") if not {"is-enabled", "is-active"} & set(a)]
                self.assertEqual(changes, [["-q", wanted, "openstick-usb-drive"]])
                self.assertEqual(self.read("etc/openstick-desktop/drive-name"), "KEEPME\n")

    def test_passwords_never_shown_or_passed_as_arguments(self):
        self.real_children()
        secrets = {"wifi": "Wq 7;\\made'up\"", "login": "Lq 8;\\made'up\"", "samba": "Sq 9;\\made'up\""}
        done = self.setup_dongle("ssid=Made Up Net", f"wifi_password={secrets['wifi']}",
                                 f"login_password={secrets['login']}", "extras=samba",
                                 f"samba_password={secrets['samba']}")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual((self.state / "chpasswd.stdin").read_bytes().decode(), f"user:{secrets['login']}\n")
        self.assertEqual((self.state / "smbpasswd.stdin").read_bytes().decode(), f"{secrets['samba']}\n" * 2)
        seen = done.output + repr(self.calls()) + str([a for r in self.calls() for a in r])
        seen += (self.root / "var/log/openstick-setup.log").read_text(encoding="utf-8")
        for secret in secrets.values():
            self.assertNotIn(secret[:6], seen)


class TestReset(ScriptCase):
    HISTORY = """Start-Date: 2026-01-02  10:00:00
Commandline: apt-get -q install -o Openstick::Setup=1 -y samba htop gone
Install: samba:arm64 (2:4.0, automatic), htop:arm64 (3.0), gone:arm64 (1)
End-Date: 2026-01-02  10:01:00

Start-Date: 2026-01-03  10:00:00
Commandline: apt install vim
Install: vim:arm64 (9.0), libvim:arm64 (9.0, automatic)
End-Date: 2026-01-03  10:01:00
"""
    OLD_HISTORY = """Start-Date: 2026-01-01  10:00:00
Commandline: apt-get install -y tigervnc-standalone-server
Install: tigervnc-standalone-server:arm64 (1.0)
End-Date: 2026-01-01  10:01:00
"""

    def setUp(self):
        super().setUp()
        self.put("var/log/apt/history.log", self.HISTORY)
        with gzip.open(self.root / "var/log/apt/history.log.1.gz", "wb") as handle:
            handle.write(self.OLD_HISTORY.encode())
        self.put("etc/systemd/network/10-wlan0.network")
        self.put("etc/NetworkManager/conf.d/99-unmanage-wlan0.conf")
        self.put("etc/dnsmasq.d/hotspot.conf")
        self.put("etc/samba/smb.conf", "[global]\ninclude = " + self.root.as_posix() + "/etc/samba/openstick-share.conf\n")
        self.put("etc/samba/openstick-share.conf")
        self.put("etc/openstick-desktop/drive-name", "X\n")
        self.put("etc/systemd/system/openstick-desktop.service")
        self.put("etc/ssh/openstick-own-host-keys")
        self.env.update(NOT_INSTALLED="gone", APT_UNUSED="samba htop tigervnc-standalone-server vim libvim gone")

    def purged(self):
        return [a[a.index("purge") + 2:] for a in self.calls("apt-get") if "purge" in a and "-s" not in a]

    def test_without_yes_nothing_happens(self):
        before = self.snapshot()
        done = self.script("reset-on-dongle.sh")
        self.assertEqual(done.returncode, 2, done.output)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls(), [["id", "-u"]])

    def test_removes_only_packages_from_marked_entries(self):
        done = self.script("reset-on-dongle.sh", "--yes")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual([sorted(p) for p in self.purged()],
                         [["htop", "samba", "tigervnc-standalone-server"]])
        self.assertEqual((self.state / "chpasswd.stdin").read_bytes(), b"user:1\n")
        self.assertFalse((self.root / "etc/openstick-desktop").exists())
        self.assertNotIn("openstick-share", self.read("etc/samba/smb.conf"))
        self.assertIn(["connection", "delete", "u2"], self.calls("nmcli"))
        self.assertNotIn(["connection", "delete", "u1"], self.calls("nmcli"))

    def test_the_hotspot_gets_its_old_name_back(self):
        self.put("etc/systemd/system/openstick-rescue.service")
        self.put("etc/openstick-rescue/hostapd.conf.original", "ssid=Openstick\n")
        self.put("etc/hostapd/hostapd.conf", "ssid=Mine\n")
        done = self.script("reset-on-dongle.sh", "--yes")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.read("etc/hostapd/hostapd.conf"), "ssid=Openstick\n")
        self.assertFalse((self.root / "etc/openstick-rescue").exists())
        self.assertFalse((self.root / "etc/systemd/system/openstick-rescue.service").exists())

    def test_the_hotspot_comes_back_without_wlan0(self):
        for name in ("ip", "networkctl"):
            self.stub(name, 'case "$*" in *wlan0*) exit 1 ;; esac')
        done = self.script("wifi-hotspot.sh")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertIn(["enable", "--now", "hostapd.service", "dnsmasq-hotspot.service"], self.calls("systemctl"))

    def test_removes_only_our_desktop_look(self):
        self.put("etc/X11/icewm/theme", "# openstick-desktop\n")
        self.put("etc/X11/icewm/menu", "prog mine ! mine\n")
        self.put("etc/X11/icewm/themes/OpenStick/default.theme")
        self.put("home/user/.icewm/prefoverride",
                 'Mine=1\nDesktopBackgroundImage="/usr/local/lib/openstick-desktop/wallpapers/layers.png"\n')
        done = self.script("reset-on-dongle.sh", "--yes")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual([p.name for p in (self.root / "etc/X11/icewm").iterdir()], ["menu"])
        self.assertEqual(self.read("home/user/.icewm/prefoverride"), "Mine=1\n")

    def test_needed_packages_are_kept(self):
        done = self.script("reset-on-dongle.sh", "--yes", APT_UNUSED="htop")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.purged(), [["htop"]])

    def refused_reset(self):
        before = self.snapshot()
        done = self.script("reset-on-dongle.sh", "--yes", APT_TAKES="precious")
        self.assertEqual(done.returncode, 1, done.output)
        self.assertIn("precious", done.output)
        return before

    def test_refused_purge_changes_no_files_or_services(self):
        before = self.refused_reset()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.purged(), [])
        for name in ("systemctl", "nmcli", "chpasswd", "systemd-run", "tailscale"):
            self.assertEqual(self.calls(name), [], name)

    def test_refused_purge_leaves_package_marks(self):
        self.refused_reset()
        marking = self.calls("apt-mark")
        self.assertTrue(marking)
        for call in marking:
            self.assertTrue(any(a.startswith("Dir::State::extended_states=") for a in call),
                            "marks must go to a copy, not to apt's own list")


class TestRescueSetup(ScriptCase):
    CONF = "etc/hostapd/hostapd.conf"
    ORIGINAL = "interface=wlan0\nssid=Openstick\nwpa=2\nwpa_passphrase=openstick\nrsn_pairwise=CCMP\n"
    NAME, PASSWORD = 'My "stick" = 2', "p=w\\1  $x"

    def setUp(self):
        super().setUp()
        self.put(self.CONF, self.ORIGINAL)
        self.stub("python3", "")
        self.put("etc/ssh/openstick-own-host-keys")

    def setup_dongle(self, *answers, **env):
        return self.script("setup-on-dongle.sh", "--answers", stdin="\n".join([*answers, "end=1", ""]), **env)

    def test_the_hotspot_gets_the_chosen_name_and_password(self):
        self.fake_script("wifi-client.sh", "WIFI_EXIT")
        for _ in range(2):
            done = self.setup_dongle("ssid=Home", f"rescue_ssid={self.NAME}", f"rescue_password={self.PASSWORD}")
            self.assertEqual(done.returncode, 0, done.output)
            self.assertEqual(self.read(self.CONF), "interface=wlan0\nwpa=2\nrsn_pairwise=CCMP\n"
                                                   f"ssid={self.NAME}\nwpa_passphrase={self.PASSWORD}\n")
        self.assertNotIn(self.PASSWORD, done.output + repr(self.calls()))
        self.assertEqual(self.read("etc/openstick-rescue/hostapd.conf.original"), self.ORIGINAL)
        calls = self.calls()
        enabled = calls.index(["systemctl", "-q", "enable", "openstick-rescue.service"])
        self.assertLess(enabled, next(i for i, c in enumerate(calls) if c[0] == "wifi-client.sh"))
        # Not while the setup uses the radio
        self.assertTrue(any("start" in c and "openstick-rescue.service" in c for c in calls[-3:]), calls[-3:])

    def test_unusable_names_and_passwords_change_nothing(self):
        for name, password in (("", "long enough"), ("x" * 33, "long enough"), ("caf\u00e9", "long enough"), (" x", "long enough"),
                               ("ok", "short"), ("ok", " long enough"), ("ok", "x" * 64), ("ok", "openstick")):
            done = self.setup_dongle(f"rescue_ssid={name}", f"rescue_password={password}")
            self.assertEqual(done.returncode, 4, (name, password, done.output))
            self.assertEqual(self.read(self.CONF), self.ORIGINAL)

    def test_not_the_name_of_your_own_wifi(self):
        self.fake_script("wifi-client.sh", "WIFI_EXIT")
        self.assertEqual(self.setup_dongle("ssid=Home", "rescue_ssid=Home", "rescue_password=long enough").returncode, 4)
        self.assertEqual(self.read(self.CONF), self.ORIGINAL)

    def test_without_the_answer_nothing_is_installed(self):
        self.assertEqual(self.setup_dongle().returncode, 0)
        self.assertEqual(self.read(self.CONF), self.ORIGINAL)
        self.assertFalse((self.root / "etc/openstick-rescue").exists())


class TestDesktopLook(ScriptCase):
    DESKTOP = SCRIPTS / "desktop"

    def test_choosing_a_wallpaper_keeps_other_settings(self):
        self.stub("icewmbg", "")
        self.stub("basename", 'n=${1##*/}; echo "${n%$2}"')
        self.put("usr/local/lib/openstick-desktop/wallpapers/layers.png")
        self.put("etc/X11/icewm/prefoverride", (self.DESKTOP / "icewm/prefoverride").read_text(encoding="utf-8"))
        home = {"HOME": (self.root / "home/user").as_posix(), "XDG_CONFIG_HOME": "", "ICEWM_PRIVCFG": "", "DISPLAY": ""}
        for _ in range(2):
            done = self.script("desktop/openstick-wallpaper", "layers", **home)
            self.assertEqual(done.returncode, 0, done.output)
        saved = self.read("home/user/.icewm/prefoverride")
        self.assertIn("TaskBarClockLeds=0", saved)
        self.assertEqual(saved.count("DesktopBackgroundImage="), 1)
        self.assertIn("wallpapers/layers.png", saved)
        done = self.script("desktop/openstick-wallpaper", "nope", **home)
        self.assertEqual(done.returncode, 2, done.output)
        self.assertIn("layers", done.output)

    def test_every_wallpaper_is_in_the_menu_and_is_a_whole_png(self):
        pictures = {p.stem: p.read_bytes() for p in (self.DESKTOP / "wallpapers").glob("*.png")}
        menu = (self.DESKTOP / "icewm/menu").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r"openstick-wallpaper (\S+)", menu)), set(pictures))
        self.assertIn("wallpapers/stick-stacked.png", (self.DESKTOP / "icewm/prefoverride").read_text(encoding="utf-8"))
        for name, data in pictures.items():
            self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB`\x82"), name)


class TestWifiClient(ScriptCase):
    PROFILE = "etc/NetworkManager/system-connections/openstick-wifi.nmconnection"

    def join(self, ssid, password):
        return self.script("wifi-client.sh", OPENSTICK_SSID=ssid, OPENSTICK_WIFI_PASSWORD=password)

    def test_awkward_names_and_passwords_are_stored_correctly(self):
        cases = (("Made Up; Net", "pass word;123"), (r'b\s "q" \ x', r"""a\b\\c 'd' "e";f\s"""),
                 (" lead:colon ", "  two leading and trailing  "))
        for ssid, password in cases:
            with self.subTest(ssid=ssid):
                # nmcli -t escapes ":" and "\" in names; a match shows as WPA3 (sae)
                escaped = ssid.replace("\\", "\\\\").replace(":", "\\:")
                self._write(self.state / "scan", f"WPA3:{escaped}\n")
                done = self.join(ssid, password)
                self.assertEqual(done.returncode, 0, done.output)
                keys = dict(line.split("=", 1) for line in self.read(self.PROFILE).splitlines() if "=" in line)
                self.assertEqual(bytes(int(b) for b in keys["ssid"].split(";") if b).decode(), ssid)
                # As NetworkManager's keyfile reader does: leading blanks dropped, then escapes
                stored = re.sub(r"\\(.)", lambda m: {"s": " "}.get(m[1], m[1]), keys["psk"].lstrip())
                self.assertEqual(stored, password)
                self.assertEqual(keys["key-mgmt"], "sae")
                self.assertIn("wifi.powersave=2", self.read("etc/NetworkManager/conf.d/openstick-wifi-power.conf"))
                self.assertNotIn("hidden", keys)
                self.assertNotIn(password, done.output + repr(self.calls()))

    def test_a_power_cut_while_joining_keeps_the_previous_network(self):
        self.put(self.PROFILE, "psk=half joined\n")
        self.put("root/openstick-wifi.previous", "psk=old made up\n")
        self.assertEqual(self.join("Made Up Net", "wrong one").returncode, 1)
        self.assertEqual(self.read(self.PROFILE), "psk=old made up\n")

    def test_the_rescue_service_is_out_of_the_way(self):
        self.stub("systemctl", "")
        for own, expected in (("", [["stop", "openstick-rescue.service"], ["--no-block", "start", "openstick-rescue.service"]]),
                              ("1", [])):
            (self.state / "calls").unlink(missing_ok=True)
            done = self.script("wifi-client.sh", OPENSTICK_SSID="Net", OPENSTICK_WIFI_PASSWORD="long enough", OPENSTICK_RESCUE=own)
            self.assertEqual(done.returncode, 0, done.output)
            self.assertEqual([c for c in self.calls("systemctl") if "openstick-rescue.service" in c and "is-active" not in c], expected)

    def test_wrong_password_puts_the_previous_profile_back(self):
        previous = "[connection]\nid=openstick-wifi\n[wifi-security]\npsk=old made up\n"
        self.put(self.PROFILE, previous)
        done = self.join("Made Up Net", "wrong one")
        self.assertEqual(done.returncode, 1, done.output)
        self.assertIn("password is wrong", done.output)
        self.assertEqual(self.read(self.PROFILE), previous)
        last = [a[:2] for a in self.calls("nmcli")][-2:]
        self.assertEqual(last, [["connection", "load"], ["connection", "up"]])
        self.assertFalse((self.root / "root/openstick-wifi.previous").exists())


@unittest.skipUnless(shutil.which("setsid") and shutil.which("flock"), "setsid or flock is missing")
class TestDetached(ScriptCase):
    def test_passes_on_output_exit_code_and_stdin(self):
        self._write(self.work / "echo.sh", 'read -r line\necho "got $line $1"\necho oops >&2\nexit 7\n')
        done = self.script("detached.sh", "echo.sh", "an arg", stdin="from stdin\n")
        self.assertEqual(done.returncode, 7, done.output)
        self.assertIn("got from stdin an arg", done.output)
        self.assertIn("oops", done.output)


if __name__ == "__main__":
    unittest.main()
