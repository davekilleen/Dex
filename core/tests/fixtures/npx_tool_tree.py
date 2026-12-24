#!/usr/bin/env python3
"""Stand-in for a tool started with npx: a parent, and the tool it started.

The parent (npx) leaves on a polite stop. The tool ignores every polite stop and
its input closing, so only a forced kill ends it.

usage: npx_tool_tree.py <marker> [arguments the tool ignores]
"""

from __future__ import annotations

import os
import signal
import sys
import time
from pathlib import Path


def main() -> int:
    marker = Path(sys.argv[1])
    tool = os.fork()
    if tool == 0:
        for stop in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            signal.signal(stop, signal.SIG_IGN)
        # Renamed into place, so a test that sees the marker reads both pids and
        # knows the tool already ignores stops.
        draft = marker.with_name(marker.name + ".draft")
        draft.write_text(f"{os.getppid()} {os.getpid()}\n", encoding="utf-8")
        os.replace(draft, marker)
    while True:
        time.sleep(0.1)


if __name__ == "__main__":
    raise SystemExit(main())
