#!/usr/bin/env python3
"""Stand-in for a google-workspace-mcp connector that stops when asked.

One process that leaves on a polite stop, so a test of how the session wrapper
ends is not also waiting out the grace period the stubborn pair fixture needs.

usage: google_workspace_mcp_stand_in.py <marker> <behaviour>

``echo``  sends back whatever it is sent.
``quit``  leaves as soon as it has started.
``talk``  sends one message and never reads.
``idle``  never reads and never writes.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

MESSAGE = b'{"jsonrpc":"2.0","method":"notifications/message","params":{"level":"info"}}\n'


def main() -> int:
    marker = Path(sys.argv[1])
    behaviour = sys.argv[2]
    if behaviour == "talk":
        os.write(1, MESSAGE)
    # Renamed into place, and only after any message is sent: a test that reads
    # the marker sees a whole pid and can rely on the message being on its way.
    draft = marker.with_name(marker.name + ".draft")
    draft.write_text(f"{os.getpid()}\n", encoding="utf-8")
    os.replace(draft, marker)
    if behaviour == "quit":
        return 0
    if behaviour == "echo":
        while chunk := os.read(0, 4096):
            os.write(1, chunk)
        return 0
    while True:
        time.sleep(0.1)


if __name__ == "__main__":
    raise SystemExit(main())
