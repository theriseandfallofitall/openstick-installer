"""Writes the chosen parts of an image and reads them all back, in one EDL session.

Started by edl.py in this folder as a program of its own, with bkerler/edl's folder on PYTHONPATH and
the arguments of a normal "edl wf FILE" command, where FILE is a JSON plan. bkerler/edl itself opens a
new session for every part, which takes longer than writing it.
"""

import json
import os
import sys

DONE = "All parts written and checked."
CHUNK_SECTORS = 16 * 1024 * 1024 // 512


def transfer(firehose, plan, report=print) -> bool:
    pieces = [
        (start + done, min(CHUNK_SECTORS, count - done))
        for start, count in plan["regions"]
        for done in range(0, count, CHUNK_SECTORS)
    ]
    total = 2 * sum(count for _, count in pieces)
    finished = 0
    with open(plan["image"], "rb") as image:
        def content(start, count):
            image.seek(start * 512)
            return image.read(count * 512).ljust(count * 512, b"\0")

        for step in ("Write", "Check"):
            for start, count in pieces:
                expected = content(start, count)
                if step == "Write":
                    ok = firehose.cmd_program_buffer(0, start, expected, display=False)
                else:
                    ok = bytes(firehose.cmd_read_buffer(0, start, count, display=False).data) == expected
                if not ok:
                    report(f"Error writing sectors {start}+{count} ({step.lower()} failed)")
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
        with open(options["<filename>"], encoding="utf-8") as plan:
            return transfer(self.firehose, json.load(plan), lambda text: print(text, flush=True))

    firehose_client.handle_firehose = handle
    edl.main(edl.args, __name__).run()


if __name__ == "__main__":
    main()
