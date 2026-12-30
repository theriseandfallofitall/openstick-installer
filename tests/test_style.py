"""Tests for the terminal look: colour only on a terminal, ASCII, width and in-place lines."""

import contextlib
import io
import os
import re
import unittest
from unittest.mock import patch

from openstick import edl, network, style, ui
from openstick.devices import get_device_by_id, get_supported_devices

ESC = "\033"
ANSI = re.compile(r"\033\[[0-9;]*[mK]")


class Terminal(io.StringIO):
    def isatty(self):
        return True


def terminal_env(**extra):
    env = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "TERM")}
    env.update(extra)
    return patch.dict(os.environ, env, clear=True)


def screens(out):
    """Everything the screens print, with invalid answers first to get the error lines too."""
    device = get_device_by_id("ufi003")
    with contextlib.redirect_stdout(out):
        ui.print_banner()
        for answers, show in ((["x", "1"], ui.show_board_menu), (["x", "1"], lambda: ui.show_action_menu(device)),
                              ([""], ui.prompt_backup_partitions)):
            with patch("builtins.input", side_effect=answers):
                show()
        for dev in get_supported_devices().values():
            ui.show_device_info(dev)
            ui.show_post_install_info("linux", device_id=dev.id)
        ui.show_flashing_warning("linux")
        ui.show_adb_guidance(device)
        ui.show_other_board_message()
        ui.show_post_install_info("linux", detected_ip="192.168.5.1", detected_imei="860123456789014")
        ui.show_post_install_info("stock")
        network.print_discovery_summary(ip="192.168.5.1", banner="SSH-2.0-OpenSSH_10.0")
    return out.getvalue()


class TestLook(unittest.TestCase):
    def assert_plain_and_narrow(self, text):
        text.encode("ascii")
        for line in ANSI.sub("", text).split("\n"):
            self.assertLessEqual(len(line), 79, line)

    def test_piped_output_has_no_escape_codes(self):
        with terminal_env():
            text = screens(io.StringIO())
        self.assertNotIn(ESC, text)
        self.assert_plain_and_narrow(text)

    def test_terminal_gets_colour(self):
        with terminal_env(), patch("openstick.style._enable_windows_ansi", return_value=True):
            text = screens(Terminal())
        self.assertIn(ESC, text)
        self.assert_plain_and_narrow(text)

    def test_no_colour_when_asked_dumb_or_unsupported(self):
        for env in ({"NO_COLOR": ""}, {"NO_COLOR": "1"}, {"TERM": "dumb"}):
            with terminal_env(**env):
                self.assertNotIn(ESC, screens(Terminal()), env)
        with terminal_env(), patch("openstick.style.sys.platform", "win32"), \
                patch("openstick.style._enable_windows_ansi", return_value=False):
            self.assertNotIn(ESC, screens(Terminal()))

    def test_stderr_gets_no_codes_when_stdout_is_piped(self):
        with terminal_env(), contextlib.redirect_stdout(io.StringIO()):
            self.assertNotIn(ESC, style.title("x", stream=Terminal()))

    def test_banner_is_short(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch("openstick.ui.print_disclaimer"):
            ui.print_banner()
        self.assertLessEqual(len(out.getvalue().strip("\n").split("\n")), 10)


class TestLiveLine(unittest.TestCase):
    def draw(self, ansi):
        out, live = Terminal(), style.LiveLine()
        with contextlib.redirect_stdout(out), patch("openstick.style.use_color", return_value=ansi):
            for columns in (100, 50, 20, 120, 8, 2, 1):
                for percent in (None, 0.0, 42.0, 100.0):
                    start = out.tell()
                    with patch("openstick.style.columns", return_value=columns):
                        live.show(*edl._spinner_versions("|", percent, 190))
                    drawn = ANSI.sub("", out.getvalue()[start:])
                    self.assertTrue(drawn.startswith("\r"))
                    self.assertNotIn("\n", drawn)
                    self.assertLess(len(drawn) - 1, columns)
            live.clear()
        self.assertNotIn("\n", out.getvalue())
        return out.getvalue()

    def test_never_reaches_the_window_width(self):
        self.assertIn("\033[K", self.draw(ansi=True))
        self.assertNotIn(ESC, self.draw(ansi=False))

    def test_narrow_window_keeps_percentage_and_time(self):
        for columns, has_left in ((80, True), (60, True), (50, False), (20, False)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), patch("openstick.style.columns", return_value=columns):
                style.LiveLine().show(*edl._spinner_versions("|", 42.0, 190))
            self.assertIn("42", out.getvalue())
            self.assertIn("03:10", out.getvalue())
            self.assertEqual("left" in out.getvalue(), has_left, columns)

    def test_shorter_line_is_padded_over_the_longer_one(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch("openstick.style.columns", return_value=80):
            live = style.LiveLine()
            live.show("a longer line")
            live.show("short")
        self.assertEqual(out.getvalue(), "\ra longer line\rshort        ")


if __name__ == "__main__":
    unittest.main()
