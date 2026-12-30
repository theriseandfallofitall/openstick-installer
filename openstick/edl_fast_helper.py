"""Writes the chosen parts of an image and reads them all back, in one EDL session.

Started by edl.py in this folder as a program of its own, with bkerler/edl's folder on PYTHONPATH and
the arguments of a normal "edl wf FILE" command, where FILE is a JSON plan. bkerler/edl itself opens a
new session for every part, which takes longer than writing it.
"""

import json
import os
import sys
import time

DONE = "All parts written and checked."
CHUNK_SECTORS = 16 * 1024 * 1024 // 512
STALL_SECONDS = 60


class Stalled(BaseException):
    """The stick has gone quiet. Not an Exception: bkerler/edl would catch that and carry on."""


def watch_usb(cdc, limit, heard) -> None:
    """Raise Stalled from cdc's read or write after limit seconds without any data either way.

    bkerler/edl's read loops repeat empty reads for ever if the stick stalls or is unplugged.
    heard[0] is when data last moved.
    """
    read, write = cdc.read, cdc.write

    def moved(ok):
        if ok:
            heard[0] = time.monotonic()
        elif time.monotonic() - heard[0] > limit:
            raise Stalled()

    def watched_read(*args, **kwargs):
        data = read(*args, **kwargs)
        moved(data)
        if not data:
            time.sleep(0.05)  # an unplugged stick fails at once, and edl logs each failure
        return data

    def watched_write(data, *args, **kwargs):
        result = write(data, *args, **kwargs)
        if data:
            moved(result is not False)
        return result

    cdc.read, cdc.write = watched_read, watched_write


def transfer(firehose, plan, copy, report=print, stall_seconds=STALL_SECONDS) -> bool:
    """Write and check the plan's regions. copy is a file name for what is read back."""
    pieces = [
        (start + done, min(CHUNK_SECTORS, count - done))
        for start, count in plan["regions"]
        for done in range(0, count, CHUNK_SECTORS)
    ]
    total = 2 * sum(count for _, count in pieces)
    finished = 0
    heard = [time.monotonic()]
    if hasattr(firehose, "cdc"):
        watch_usb(firehose.cdc, stall_seconds, heard)
    # A rejected <program> command still returns True, so what edl logs as an error counts too
    errors = []
    log_error = getattr(firehose, "error", None)

    def note_error(*args):
        errors.append(args)
        if log_error:
            log_error(*args)

    firehose.error = note_error
    with open(plan["image"], "rb") as image:
        def content(start, count):
            image.seek(start * 512)
            return image.read(count * 512).ljust(count * 512, b"\0")

        def read_back(start, count):
            # cmd_read_buffer would do, but fetches 512 bytes at a time: under 1 MB/s instead of 12
            if os.path.exists(copy):
                os.remove(copy)
            if not firehose.cmd_read(0, start, count, copy, display=False):
                return None
            with open(copy, "rb") as data:
                return data.read()

        for step in ("Write", "Check"):
            for start, count in pieces:
                expected = content(start, count)
                heard[0] = time.monotonic()
                errors.clear()
                reason = ""
                try:
                    if step == "Write":
                        ok = firehose.cmd_program_buffer(0, start, expected, display=False) and not errors
                    else:
                        ok = read_back(start, count) == expected
                except Stalled:
                    ok, reason = False, f": no data from the stick for {stall_seconds:g} s, unplugged or stalled"
                except Exception as err:
                    ok, reason = False, f": {err!r}"
                if not ok:
                    report(f"Error writing sectors {start}+{count} ({step.lower()} failed{reason})")
                    return False
                finished += count
                report(f"Progress: {100 * finished / total:.1f}% {step}")
    # bkerler/edl can end normally after a connection problem, so success has to be said
    report(DONE)
    return True


def main() -> None:
    # Python looks in this script's own folder first, where edl.py is the installer's, not bkerler/edl
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.abspath(p) != here]
    import edl  # bkerler/edl, which reads sys.argv when it is imported
    from edlclient.Library.firehose_client import firehose_client

    def handle(self, _cmd, options):
        name = options["<filename>"]
        with open(name, encoding="utf-8") as plan:
            return transfer(self.firehose, json.load(plan), name + ".copy", lambda text: print(text, flush=True))

    firehose_client.handle_firehose = handle
    edl.main(edl.args, __name__).run()


if __name__ == "__main__":
    main()
