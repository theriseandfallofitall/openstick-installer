"""Tests for the service that starts the dongle's own hotspot. Nothing of it runs a real command here."""

import http.client
import importlib.util
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dongle" / "rescue" / "openstick-rescue.py"
spec = importlib.util.spec_from_file_location("openstick_rescue", SCRIPT)
rescue = importlib.util.module_from_spec(spec)
# Everything in scripts/dongle/ goes to the dongle, so leave no __pycache__ there
with patch.object(sys, "dont_write_bytecode", True):
    spec.loader.exec_module(rescue)

ADDRESSES = "1: lo    inet 127.0.0.1/8 scope host lo\n3: usb0    inet 192.168.5.1/24 brd 192.168.5.255 scope global usb0\n"


class Stop(Exception):
    pass


class TestReachable(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sys = Path(tmp.name)
        for name, value in (("SYS", self.sys), ("DESKTOP_PASSWORD", self.sys / "none")):
            patcher = patch.object(rescue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def usb(self, state, packets):
        for path, text in (("udc/ci_hdrc.0/state", state), ("net/usb0/statistics/rx_packets", packets)):
            (self.sys / path).parent.mkdir(parents=True, exist_ok=True)
            (self.sys / path).write_text(text + "\n")

    def test_only_a_computer_that_talks_counts(self):
        self.assertFalse(rescue.computer_on_usb())
        for state, packets, expected in (("configured", "12", True), ("configured", "0", False),
                                         ("not attached", "12", False), ("powered", "0", False)):
            self.usb(state, packets)
            self.assertEqual(rescue.computer_on_usb(), expected, (state, packets))

    def test_sessions(self):
        line = "0      0      {}      10.0.0.9:5555\n"
        for local, ports, only, expected in (
            ("192.168.5.1:22", {"22"}, None, True),
            ("[::ffff:192.168.5.1]:22", {"22"}, None, True),
            ("192.168.1.20:22", {"22"}, None, False),  # left over from a Wi-Fi that is gone
            ("127.0.0.1:22", {"22"}, None, False),
            ("192.168.5.1:445", {"22"}, None, False),
            ("192.168.4.1:6080", {"22", "6080"}, rescue.IP, True),
            ("192.168.5.1:6080", {"22", "6080"}, rescue.IP, False),
        ):
            with patch.object(rescue, "run", side_effect=lambda *c, **_: ADDRESSES if c[0] == "ip" else line.format(local)):
                self.assertEqual(rescue.sessions(ports, only), expected, local)

    def test_who_is_on_the_hotspot(self):
        for answer, expected in (("", False), ("02:00:00:00:00:01\nflags=[AUTH]\n", True), ("Failed to connect to hostapd", True)):
            with patch.object(rescue, "run", return_value=answer):
                self.assertEqual(rescue.someone_joined(), expected)

    def test_wifi_state(self):
        for text, expected in (("100 (connected)\n", 100), ("10 (unmanaged)\n", 10), ("", 0)):
            with patch.object(rescue, "run", return_value=text):
                self.assertEqual(rescue.wifi_state(), expected)


class TestMain(unittest.TestCase):
    def rounds(self, reachable, permanent=False, wanted=(None,), joined=""):
        """Run main() with a clock that moves only when it sleeps, until `reachable` runs out."""
        clock = [0.0]
        with patch.object(rescue, "signal"), patch.object(rescue, "wifi_state", return_value=30), \
             patch.object(rescue, "PREVIOUS", Path("not there")), patch.object(rescue, "permanent_hotspot", return_value=permanent), \
             patch.object(rescue, "reachable", side_effect=[*reachable, Stop]), \
             patch.object(rescue, "rescue", side_effect=[*wanted, *[None] * 50]) as hotspot, \
             patch.object(rescue, "join", return_value=joined) as join, patch.object(rescue, "log"), \
             patch.object(rescue.time, "monotonic", side_effect=lambda: clock[0]), \
             patch.object(rescue.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            with self.assertRaises(Stop):
                rescue.main()
        return hotspot.call_args_list, join.call_args_list

    def test_only_after_a_while_without_any_connection(self):
        wait = rescue.GRACE // rescue.POLL
        self.assertEqual(len(self.rounds([True] * 60)[0]), 0)
        self.assertEqual(len(self.rounds([False] * wait)[0]), 0)
        self.assertEqual(len(self.rounds([False] * (wait + 1))[0]), 1)
        # A short interruption starts the wait again
        self.assertEqual(len(self.rounds([False] * (wait - 1) + [True] + [False] * (wait - 1))[0]), 0)
        # After each round the usual Wi-Fi gets its chance
        self.assertEqual(len(self.rounds([False] * (wait + 1) * 2)[0]), 2)

    def test_a_failed_join_is_told_on_the_next_page(self):
        wait = rescue.GRACE // rescue.POLL + 1
        shown, joined = self.rounds([False] * wait * 2, wanted=[("Net", "long enough")], joined="The password is wrong.")
        self.assertEqual([c.args for c in joined], [("Net", "long enough")])
        self.assertEqual([c.args[0] for c in shown], ["", "The password is wrong."])


class TestJoin(unittest.TestCase):
    def script(self, text):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "wifi-client.sh").write_text(text, newline="\n")
        return patch.object(rescue, "LIB", Path(tmp.name))

    @unittest.skipIf(os.name == "nt", "needs process groups")
    def test_reasons_and_stopping_halfway(self):
        with patch.object(rescue, "log"):
            with self.script('[ "$OPENSTICK_SSID$OPENSTICK_RESCUE" = Net1 ]\n'):
                self.assertEqual(rescue.join("Net", ""), "")
            with self.script("echo '[-] The password is wrong.' >&2; exit 1\n"):
                self.assertEqual(rescue.join("Net", ""), "The password is wrong.")
            with self.script("trap 'echo back > \"$0.done\"; exit 1' TERM\nkill -USR1 $PPID\nsleep 20\n") as folder:
                def stop(*_):
                    raise SystemExit
                self.addCleanup(signal.signal, signal.SIGUSR1, signal.signal(signal.SIGUSR1, stop))
                with self.assertRaises(SystemExit):
                    rescue.join("Net", "")
                self.assertTrue((folder / "wifi-client.sh.done").exists())


class TestPage(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.password = Path(self.tmp.name) / "password"
        for name, value in (("DESKTOP_PASSWORD", self.password), ("NOVNC", self.tmp.name)):
            patcher = patch.object(rescue, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.page = rescue.Page(['Cafe "><script>'], "It failed & more")
        self.page.start(("127.0.0.1", 0))
        self.addCleanup(self.page.stop)

    def ask(self, method, path, body=None, host=rescue.IP):
        connection = http.client.HTTPConnection("127.0.0.1", self.page.server.server_address[1], timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body, {"Host": host})
        answer = connection.getresponse()
        return answer.status, answer.getheader("Location"), answer.read().decode()

    def test_what_phones_ask_for_leads_to_the_page(self):
        for host, path in (("connectivitycheck.gstatic.com", "/generate_204"), ("captive.apple.com", "/"),
                           ("www.msftconnecttest.com", "/connecttest.txt"), (rescue.IP, "/other")):
            self.assertEqual(self.ask("GET", path, host=host)[:2], (302, "http://192.168.4.1/"), host)
        self.assertFalse(self.page.visited)

    def test_the_page(self):
        status, _, text = self.ask("GET", "/")
        self.assertEqual(status, 200)
        self.assertTrue(self.page.visited)
        self.assertIn("It failed &amp; more", text)
        self.assertNotIn('"><script>', text)
        self.assertIn("not installed", text)
        self.password.write_text("0a1b2c3d")
        self.assertIn(":6080/vnc.html?autoconnect=true&amp;resize=scale#password=0a1b2c3d", self.ask("GET", "/")[2])

    def test_joining_a_network(self):
        def form(**fields):
            return urlencode({"token": self.page.token, "ssid": "Caf\u00e9", "password": "p&w=1 +%", **fields})
        for body, status in ((form(token="x"), 403), (form(ssid=""), 400), (form(ssid="a\nb"), 400),
                             (form(password="short"), 400), ("x" * 5000, 400)):
            self.assertEqual(self.ask("POST", "/wifi", body)[0], status)
        self.assertEqual(self.ask("POST", "/wifi", form(), host="evil.example")[0], 400)
        self.assertIsNone(self.page.wanted)
        self.assertEqual(self.ask("POST", "/wifi", form())[0], 200)
        # The answer is sent first, and then the network is passed on
        for _ in range(100):
            if self.page.wanted:
                break
            rescue.time.sleep(0.02)
        self.assertEqual(self.page.wanted, ("Caf\u00e9", "p&w=1 +%"))


if __name__ == "__main__":
    unittest.main()
