"""Terminal look: rulers, titles, colour and the progress bar. ASCII only, no line over 79 columns."""

import os
import shutil
import sys
from typing import Optional

WIDTH = 65

BOLD = "1"
RED = "31"
GREEN = "32"
YELLOW = "33"
CYAN = "36"


def _enable_windows_ansi(stream) -> bool:
    """Turn on ANSI codes in the old Windows console. False if this console cannot show them."""
    try:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel32 = ctypes.windll.kernel32
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(stream.fileno()))
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        # ENABLE_PROCESSED_OUTPUT | ENABLE_VIRTUAL_TERMINAL_PROCESSING
        return bool(mode.value & 0x0004 or kernel32.SetConsoleMode(handle, mode.value | 0x0005))
    except (ImportError, AttributeError, OSError, ValueError):
        return False


def use_color(stream=None) -> bool:
    """Colour only on a real terminal, and never if stdout is piped."""
    if "NO_COLOR" in os.environ or os.environ.get("TERM") == "dumb":
        return False
    for out in (sys.stdout, stream or sys.stdout):
        try:
            if not out.isatty():
                return False
        except (AttributeError, ValueError):
            return False
    return sys.platform != "win32" or _enable_windows_ansi(stream or sys.stdout)


def paint(text: str, color: str, stream=None) -> str:
    return f"\033[{color}m{text}\033[0m" if use_color(stream) else text


def rule(char: str = "=", color: Optional[str] = None, stream=None) -> str:
    line = char * WIDTH
    return paint(line, color, stream) if color else line


def title(text: str, char: str = "=", color: str = CYAN, stream=None) -> str:
    """'==[ text ]=====', or the text between two rulers if it is too long for that."""
    head, tail = f"{char * 2}[ ", " ]"
    fill = WIDTH - len(head) - len(text) - len(tail)
    if fill < 2:
        return "\n".join((rule(char, color, stream), f"  {text}", rule(char, color, stream)))
    return paint(head, color, stream) + paint(text, BOLD, stream) + paint(tail + char * fill, color, stream)


def key(label) -> str:
    """The '[1]' in front of a menu choice."""
    return paint(f"[{label}]", CYAN)


def columns() -> int:
    return shutil.get_terminal_size((80, 24)).columns


class LiveLine:
    """
    A line redrawn in place. "\r" only goes back to the start of the last row, so the line must
    never wrap: the window width is read again at every redraw.
    """

    def __init__(self):
        self.drawn = 0

    def show(self, *versions: str) -> None:
        """Draw the first version that fits, longest first. The last one is cut if need be."""
        width = max(0, min(columns() - 1, 79))
        text = next((v for v in versions if len(v) <= width), versions[-1][:width])
        if use_color():
            end = "\033[K"
        else:
            end = " " * max(0, min(self.drawn, width) - len(text))
        sys.stdout.write("\r" + text + end)
        sys.stdout.flush()
        self.drawn = len(text)

    def clear(self) -> None:
        if use_color():
            sys.stdout.write("\r\033[K")
        else:
            sys.stdout.write("\r" + " " * max(0, min(self.drawn, columns() - 1)) + "\r")
        sys.stdout.flush()
        self.drawn = 0


def bar(percent: float, width: int = 22) -> str:
    """'[=====>....]' for 0 to 100 percent."""
    filled = max(0, min(width, int(width * percent / 100)))
    head = ">" if 0 < percent and filled < width else ""
    return f"[{'=' * filled}{head}{'.' * (width - filled - len(head))}]"
