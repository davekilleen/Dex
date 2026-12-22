"""Windows job objects: end a command together with everything it started.

Windows has no process groups to kill, and ending a process leaves its children
running. Processes started by a member of a job join that job too, so
terminating the job ends the whole tree, including children whose own parent
has already exited.
"""

import subprocess

_CREATE_SUSPENDED = 0x00000004


class WindowsJob:
    """One job object holding one command. Only usable on Windows."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
        kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel32.TerminateJobObject.restype = wintypes.BOOL
        kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        ntdll = ctypes.WinDLL("ntdll")
        ntdll.NtResumeProcess.restype = wintypes.LONG
        ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)

        self._ctypes = ctypes
        self._kernel32 = kernel32
        self._ntdll = ntdll
        self._handle = kernel32.CreateJobObjectW(None, None)
        if not self._handle:
            raise self._last_error()

    def __enter__(self) -> "WindowsJob":
        return self

    def __exit__(self, *_exc_info) -> None:
        self._kernel32.CloseHandle(self._handle)

    def popen(self, command: list[str], **kwargs) -> subprocess.Popen:
        """Start ``command`` inside this job."""
        # Suspended until it is in the job: a child started before that would
        # stay outside it and survive terminate().
        process = subprocess.Popen(command, creationflags=_CREATE_SUSPENDED, **kwargs)
        try:
            handle = int(process._handle)
            if not self._kernel32.AssignProcessToJobObject(self._handle, handle):
                raise self._last_error()
            # Popen has already closed the thread handle ResumeThread needs.
            status = self._ntdll.NtResumeProcess(handle)
            if status < 0:
                raise OSError(f"could not resume the process (NTSTATUS {status & 0xFFFFFFFF:#010x})")
        except BaseException:
            with process:
                process.kill()
            raise
        return process

    def terminate(self) -> None:
        """End every process in the job."""
        if not self._kernel32.TerminateJobObject(self._handle, 1):
            raise self._last_error()

    def _last_error(self) -> OSError:
        return self._ctypes.WinError(self._ctypes.get_last_error())
