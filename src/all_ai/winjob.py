"""Windows Job Object: end a worker's whole process tree, even after its parent has already exited.

`taskkill /T` follows parent -> child links, so it finds nothing once the CLI itself has exited and left helpers
behind (those helpers can also keep our stdout pipe open). A Job Object keeps track of every descendant regardless,
and with KILL_ON_JOB_CLOSE the OS ends them all if this server dies. Off Windows, or if the OS refuses
(for example the server already runs inside a job that forbids nesting), every method is a harmless no-op.
"""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMIT_INFORMATION = 9
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001


class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                               "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class _Extended(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _Basic), ("IoInfo", _IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = wintypes.HANDLE
    k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k.TerminateJobObject.argtypes = [wintypes.HANDLE, ctypes.c_uint]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


class ProcessJob:
    def __init__(self) -> None:
        self._k = None
        self._h = None
        if os.name != "nt":
            return
        try:
            k = _kernel32()
            h = k.CreateJobObjectW(None, None)
            if not h:
                return
            info = _Extended()
            info.BasicLimitInformation.LimitFlags = _KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(h, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
                k.CloseHandle(h)
                return
            self._k, self._h = k, h
        except (OSError, AttributeError):
            self._k = self._h = None

    @property
    def active(self) -> bool:
        return self._h is not None

    def assign(self, pid: int) -> bool:
        """Put a freshly started process (and so everything it starts from now on) into the job."""
        if self._h is None:
            return False
        ph = self._k.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
        if not ph:
            return False
        try:
            return bool(self._k.AssignProcessToJobObject(self._h, ph))
        finally:
            self._k.CloseHandle(ph)

    def kill(self) -> None:
        if self._h is not None:
            self._k.TerminateJobObject(self._h, 1)

    def close(self) -> None:
        if self._h is not None:
            self._k.CloseHandle(self._h)  # KILL_ON_JOB_CLOSE ends any survivor
            self._h = None
