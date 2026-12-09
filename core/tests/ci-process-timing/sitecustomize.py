"""Opt-in timing for the short subprocess calls made by hosted tests."""

import functools
import json
import os
import subprocess
import threading
from pathlib import Path
from time import monotonic

_OUTPUT = os.environ.get("DEX_CI_PROCESS_TIMING")
_PHASE = os.environ.get("DEX_CI_PROCESS_PHASE", "unknown")
_IN_RUN = threading.local()
_GIT_OPERATIONS = frozenset(
    {
        "archive",
        "cat-file",
        "check-ignore",
        "clone",
        "config",
        "diff",
        "fetch",
        "for-each-ref",
        "hash-object",
        "ls-files",
        "ls-remote",
        "ls-tree",
        "merge-base",
        "rev-parse",
        "show",
        "status",
    }
)


def _operation(command):
    args = command if isinstance(command, (tuple, list)) else (command,)
    if not args or not isinstance(args[0], (str, os.PathLike)):
        return "other"
    binary = Path(args[0]).name
    if binary == "git":
        for arg in args[1:]:
            if isinstance(arg, str) and arg in _GIT_OPERATIONS:
                return f"git {arg}"
        return "git other"
    if binary.startswith("python"):
        return "python"
    if binary in {"bash", "node", "npm", "ps", "sh"}:
        return binary
    return "other"


def _measure(call, command, timeout, args, kwargs):
    test = os.environ.get("PYTEST_CURRENT_TEST")
    if not test or not isinstance(timeout, (int, float)) or not 0 <= timeout <= 10:
        return call(*args, **kwargs)
    started = monotonic()
    timed_out = False
    try:
        return call(*args, **kwargs)
    except subprocess.TimeoutExpired:
        timed_out = True
        raise
    finally:
        elapsed = monotonic() - started
        sample = json.dumps(
            {
                "test": test.split("[", 1)[0].split(" (", 1)[0],
                "operation": _operation(command),
                "phase": _PHASE,
                "seconds": round(elapsed, 6),
                "timeout": timeout,
                "timed_out": timed_out,
            }
        )
        with open(_OUTPUT, "ab", buffering=0) as stream:
            stream.write((sample + "\n").encode("utf-8"))


def _wrap_run(run):
    @functools.wraps(run)
    def timed_run(*args, **kwargs):
        previous = getattr(_IN_RUN, "active", False)
        _IN_RUN.active = True
        try:
            command = args[0] if args else kwargs.get("args")
            return _measure(run, command, kwargs.get("timeout"), args, kwargs)
        finally:
            _IN_RUN.active = previous

    return timed_run


def _wrap_process_method(method, timeout_position):
    @functools.wraps(method)
    def timed_method(process, *args, **kwargs):
        if getattr(_IN_RUN, "active", False):
            return method(process, *args, **kwargs)
        timeout = kwargs.get("timeout", args[timeout_position] if len(args) > timeout_position else None)
        _IN_RUN.active = True
        try:
            return _measure(method, process.args, timeout, (process, *args), kwargs)
        finally:
            _IN_RUN.active = False

    return timed_method


if _OUTPUT:
    subprocess.run = _wrap_run(subprocess.run)
    subprocess.Popen.wait = _wrap_process_method(subprocess.Popen.wait, 0)
    subprocess.Popen.communicate = _wrap_process_method(subprocess.Popen.communicate, 1)
