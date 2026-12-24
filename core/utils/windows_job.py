"""Windows job objects: end a command together with everything it started.

Windows has no process groups to kill, and ending a process leaves its children
running. Processes started by a member of a job join that job too, so
terminating the job ends the whole tree, including children whose own parent
has already exited.
"""

import subprocess

_CREATE_SUSPENDED = 0x00000004
_EXTENDED_LIMIT_INFORMATION = 9
_KILL_ON_JOB_CLOSE = 0x00002000


class WindowsJob:
    """One job object holding one command. Only usable on Windows.

    With ``ends_with_owner`` Windows also ends everything in the job when the
    process that made it ends, however that happens.
    """

    def __init__(self, *, ends_with_owner: bool = False) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel32.SetInformationJobObject.restype = wintypes.BOOL
        kernel32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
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
        if ends_with_owner:
            try:
                self._end_when_last_handle_closes()
            except BaseException:
                self.close()
                raise

    def __enter__(self) -> "WindowsJob":
        return self

    def __exit__(self, *_exc_info) -> None:
        self.close()

    def close(self) -> None:
        """Let go of the job; one made with ``ends_with_owner`` ends with this."""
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

    def _end_when_last_handle_closes(self) -> None:
        # The only handle is this process's, and Windows closes it when the
        # process ends, a kill included. The handle is not inheritable: a child
        # holding one would keep the job, and so itself, alive.
        ctypes = self._ctypes
        from ctypes import wintypes

        class BasicLimits(ctypes.Structure):
            _fields_ = (
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            )

        class ExtendedLimits(ctypes.Structure):
            _fields_ = (
                ("BasicLimitInformation", BasicLimits),
                ("IoInfo", ctypes.c_ulonglong * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            )

        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
        if not self._kernel32.SetInformationJobObject(
            self._handle, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            raise self._last_error()

    def _last_error(self) -> OSError:
        return self._ctypes.WinError(self._ctypes.get_last_error())
