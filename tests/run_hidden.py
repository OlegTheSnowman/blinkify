"""Runs a command on a hidden, private Windows desktop and prints its output.

Prevents: test windows popping up on the user's screen and the screen reader
announcing every one of them while tests run. The child gets its own desktop
(CreateDesktop), which nobody sees; the user's desktop is never switched.
Limits: some things behave differently there (no real audio session check,
no focus from the user), so hand testing in NVDA is still needed.

Usage: python tests/run_hidden.py tests/ui_smoke.py [args...]
The command is run with the same Python. Exit code is the child's.

python tests/run_hidden.py --exe path\\to\\App.exe [seconds]
starts a GUI program instead, waits (default 10 s), prints the titles of the
windows it opened on the hidden desktop, then closes it. A crash dialog
shows up there as a title, which is how a broken build is caught.
"""

import ctypes
import os
import subprocess
import sys
import tempfile
import uuid
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_ALL = 0x10000000
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x100
INFINITE = 0xFFFFFFFF


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
                ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p]
user32.CloseDesktop.argtypes = [wintypes.HANDLE]


def _window_titles(desk):
    titles = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _lp):
        n = user32.GetWindowTextLengthW(hwnd)
        if n and user32.IsWindowVisible(hwnd):
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            titles.append(buf.value)
        return True
    user32.EnumDesktopWindows(desk, proc(cb), 0)
    return titles


def run_hidden(args, timeout_s=300, list_windows=False):
    name = "blinkify-test-" + uuid.uuid4().hex[:8]
    desk = user32.CreateDesktopW(name, None, None, 0, GENERIC_ALL, None)
    if not desk:
        raise ctypes.WinError(ctypes.get_last_error())
    out_path = os.path.join(tempfile.mkdtemp(), "out.txt")
    try:
        with open(out_path, "wb") as out:
            import msvcrt
            handle = msvcrt.get_osfhandle(out.fileno())
            kernel32.SetHandleInformation(wintypes.HANDLE(handle), 1, 1)  # inheritable
            si = STARTUPINFO()
            si.cb = ctypes.sizeof(si)
            si.lpDesktop = name
            si.dwFlags = STARTF_USESTDHANDLES
            si.hStdOutput = si.hStdError = handle
            pi = PROCESS_INFORMATION()
            cmd = subprocess.list2cmdline(args)
            env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
            env_block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in env.items()) + "\0")
            ok = kernel32.CreateProcessW(None, ctypes.create_unicode_buffer(cmd), None, None, True,
                                         CREATE_NO_WINDOW | 0x400, env_block, os.getcwd(),
                                         ctypes.byref(si), ctypes.byref(pi))
            if not ok:
                raise ctypes.WinError(ctypes.get_last_error())
            waited = kernel32.WaitForSingleObject(pi.hProcess, int(timeout_s * 1000))
            titles = _window_titles(desk) if list_windows else []
            if waited != 0:
                kernel32.TerminateProcess(pi.hProcess, 9)
                kernel32.WaitForSingleObject(pi.hProcess, 5000)
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            kernel32.CloseHandle(pi.hThread)
            kernel32.CloseHandle(pi.hProcess)
        with open(out_path, encoding="utf-8", errors="replace") as f:
            output = f.read()
        if list_windows:
            output += "windows: " + repr(titles) + "\n"
            return (0 if waited != 0 else code.value), output + ("still running after the wait, closed\n" if waited != 0 else "exited early\n")
        if waited != 0:
            output += f"\n[timed out after {timeout_s}s and was killed]"
            return 124, output
        return code.value, output
    finally:
        user32.CloseDesktop(desk)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    if sys.argv[1] == "--exe":
        rc, text = run_hidden([sys.argv[2]], timeout_s=float(sys.argv[3]) if len(sys.argv) > 3 else 10,
                              list_windows=True)
        sys.stdout.write(text)
        sys.exit(rc)
    rc, text = run_hidden([sys.executable] + sys.argv[1:])
    sys.stdout.write(text)
    sys.exit(rc)
