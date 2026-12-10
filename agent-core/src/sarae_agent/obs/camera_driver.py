"""The virtual camera driver for the no-OBS mode: OBS Virtual Camera, shipped with the installer.

Customer PCs with 8 GB RAM have no OBS. The installer carries only OBS's virtual camera driver (two DLLs, the
placeholder image and its GPLv2 license) in ``<install dir>\\obs-virtualcam\\``; it is not registered at install
time (the installer runs without admin rights). The operator registers it once from the LIVE mode settings, which
asks Windows for admin rights (one UAC prompt): the files are copied to ``%ProgramFiles%\\Sarae Virtual Camera\\``
and registered from there. Never from the install folder: every app that lists cameras (TikTok LIVE Studio)
loads the DLL and locks it, so an update could not overwrite it ("error opening file for writing"), and the
per-user install folder is writable without admin rights while elevated programs load the DLL too.
The uninstaller unregisters it again (desktop/src-tauri/windows/hooks.nsh), but not when the installer runs it to
upgrade, and only when the registration points into that folder (or the install folder of older versions).

This driver, unlike Unity Capture, offers TikTok LIVE Studio exactly the size Studio sends (portrait 720x1280).
A PC with OBS Studio installed has it already: then nothing is installed.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from sarae_agent.errors import AgentError

log = logging.getLogger("sarae.camera")

CLSID = "{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"
FOLDER = "obs-virtualcam"
DLLS = ("obs-virtualcam-module32.dll", "obs-virtualcam-module64.dll")
TARGET_NAME = "Sarae Virtual Camera"  # under %ProgramFiles%; hooks.nsh uses the same name
ERROR_CANCELLED = 1223


def registered_path() -> str | None:
    """The 64-bit DLL Windows uses for "OBS Virtual Camera", or None when it is not installed."""
    if os.name != "nt":
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rf"SOFTWARE\Classes\CLSID\{CLSID}\InprocServer32", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            value, _ = winreg.QueryValueEx(key, "")
    except OSError:
        return None
    return str(value) if value and Path(str(value)).is_file() else None


def bundled_folder() -> Path | None:
    """``<install dir>\\obs-virtualcam`` of a packaged build; None in a source run."""
    if not getattr(sys, "frozen", False):
        return None
    candidate = Path(sys.executable).parent / FOLDER
    return candidate if all((candidate / name).is_file() for name in DLLS) else None


def target_folder() -> Path:
    """Where the driver is registered from: a folder only admins can write, outside the install folder."""
    program_files = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return Path(program_files) / TARGET_NAME


def status() -> dict:
    path = registered_path()
    bundled = bundled_folder()
    return {"installed": path is not None, "path": path, "can_install": path is None and bundled is not None}


def _run_elevated(arguments: str, timeout_ms: int = 120_000, verb: str = "runas") -> int:
    """cmd.exe with admin rights (one UAC prompt); returns its exit code."""
    import ctypes
    from ctypes import wintypes

    class SHELLEXECUTEINFOW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", wintypes.HWND),
                    ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                    ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]

    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040  # SEE_MASK_NOCLOSEPROCESS
    info.lpVerb = verb
    info.lpFile = str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "cmd.exe")
    info.lpParameters = arguments
    info.nShow = 0  # SW_HIDE
    shell32, kernel32 = ctypes.windll.shell32, ctypes.windll.kernel32
    if not shell32.ShellExecuteExW(ctypes.byref(info)):
        error = ctypes.GetLastError()
        if error == ERROR_CANCELLED:
            raise AgentError("CAMERA_DRIVER_CANCELLED", "Bạn đã không cho quyền admin nên chưa cài được driver camera ảo.")
        raise AgentError("CAMERA_DRIVER_FAILED", f"Không chạy được trình cài driver (lỗi Windows {error}).")
    try:
        kernel32.WaitForSingleObject(info.hProcess, timeout_ms)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(info.hProcess)


def install(run_elevated=_run_elevated) -> dict:
    """Register the bundled driver (32- and 64-bit, so 32-bit apps see the camera too)."""
    if registered_path() is not None:
        return status()
    folder = bundled_folder()
    if folder is None:
        raise AgentError("CAMERA_DRIVER_MISSING", "Bộ cài không có driver camera ảo. Cài lại Sarae Live Studio "
                                                  "bản mới, hoặc cài OBS Studio để có OBS Virtual Camera.")
    target = target_folder()
    # A copy that fails because an older DLL is still loaded keeps that DLL, which works: register it anyway.
    commands = " & ".join([f'mkdir "{target}" 2>nul', f'copy /y "{folder}\\*" "{target}" >nul',
                           *(f'regsvr32.exe /i /s "{target / name}"' for name in DLLS)])
    log.info("Cài driver camera ảo từ %s vào %s", folder, target)
    code = run_elevated(f"/c {commands}")
    if registered_path() is None:
        raise AgentError("CAMERA_DRIVER_FAILED", f"Đăng ký driver camera ảo không thành công (mã {code}).")
    return status()
