"""System RAM and per-process working sets (Windows), for the supervisor's resource guard."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt


class MemoryStatus(ct.Structure):
    _fields_ = [("length", wt.DWORD), ("load", wt.DWORD)] + [
        (key, ct.c_ulonglong) for key in ("total", "available", "page_total", "page_available",
                                        "virtual_total", "virtual_available", "extended")]


class ProcessMemory(ct.Structure):
    _fields_ = [("cb", wt.DWORD), ("faults", wt.DWORD)] + [
        (key, ct.c_size_t) for key in ("peak_ws", "ws", "quota_peak_paged", "quota_paged",
                                      "quota_peak_nonpaged", "quota_nonpaged", "pagefile",
                                      "peak_pagefile", "private")]


def ram_sample(project_pids):
    kernel, psapi = ct.windll.kernel32, ct.windll.psapi
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ct.POINTER(wt.DWORD)]
    psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ct.POINTER(ProcessMemory), wt.DWORD]
    memory = MemoryStatus(length=ct.sizeof(MemoryStatus))
    if not kernel.GlobalMemoryStatusEx(ct.byref(memory)):
        raise ct.WinError()
    ids, needed = (wt.DWORD * 8192)(), wt.DWORD()
    if not psapi.EnumProcesses(ids, ct.sizeof(ids), ct.byref(needed)):
        raise ct.WinError()
    groups = {name: {"ws": 0, "private": 0, "pids": []} for name in ("ollama", "m1")}
    for pid in list(ids)[:needed.value // ct.sizeof(wt.DWORD)]:
        handle = kernel.OpenProcess(0x1000 | 0x10, False, pid)
        if not handle:
            continue
        try:
            name, size = ct.create_unicode_buffer(32768), wt.DWORD(32768)
            if not kernel.QueryFullProcessImageNameW(handle, 0, name, ct.byref(size)):
                continue
            group = "m1" if pid in project_pids else "ollama" if "ollama" in name.value.lower() else None
            if group:
                counters = ProcessMemory(cb=ct.sizeof(ProcessMemory))
                if not psapi.GetProcessMemoryInfo(handle, ct.byref(counters), ct.sizeof(counters)):
                    raise ct.WinError()
                groups[group]["ws"] += counters.ws
                groups[group]["private"] += counters.private
                groups[group]["pids"].append(pid)
        finally:
            kernel.CloseHandle(handle)
    return {"ram_total": memory.total, "ram_available": memory.available,
            "ram_used": memory.total - memory.available, **groups}


def process_memory(pid):
    """Working set and private bytes of one process (e.g. the supervisor itself), or None."""
    kernel, psapi = ct.windll.kernel32, ct.windll.psapi
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ct.POINTER(ProcessMemory), wt.DWORD]
    handle = kernel.OpenProcess(0x1000 | 0x10, False, pid)
    if not handle:
        return None
    try:
        counters = ProcessMemory(cb=ct.sizeof(ProcessMemory))
        if not psapi.GetProcessMemoryInfo(handle, ct.byref(counters), ct.sizeof(counters)):
            return None
        return {"ws": counters.ws, "private": counters.private}
    finally:
        kernel.CloseHandle(handle)
