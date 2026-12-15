"""Windows silent pythonw.exe launcher and Startup folder shortcut management."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from .config import PROJECT_ROOT

SHORTCUT_NAME = "AI Right Click.lnk"


def find_pythonw() -> Path:
    """Locate pythonw.exe matching the active Python interpreter."""
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    if candidate.is_file():
        return candidate
    found = shutil.which("pythonw")
    if found:
        return Path(found)
    return exe


def is_running_silent() -> bool:
    """Return True when running without a console window (pythonw.exe)."""
    return Path(sys.executable).name.lower() == "pythonw.exe" or sys.stdout is None


def get_startup_dir() -> Path:
    """Return the current user's Windows Startup folder."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    return Path.home() / "AppData" / "Roaming" / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def get_startup_shortcut_path(startup_dir: Path | None = None) -> Path:
    """Return the path of the AI Right Click Startup shortcut."""
    base = startup_dir or get_startup_dir()
    return base / SHORTCUT_NAME


def is_startup_enabled(startup_dir: Path | None = None) -> bool:
    """Return True if the Windows Startup shortcut exists."""
    return get_startup_shortcut_path(startup_dir).is_file()


def enable_startup(startup_dir: Path | None = None) -> Path:
    """Create a Windows Startup .lnk shortcut launching main.py via pythonw.exe."""
    import win32com.client

    shortcut_path = get_startup_shortcut_path(startup_dir)
    shortcut_path.parent.mkdir(parents=True, exist_ok=True)

    pyw = find_pythonw()
    entry = PROJECT_ROOT / "main.py"

    shell = win32com.client.Dispatch("WScript.Shell")
    shortcut = shell.CreateShortcut(str(shortcut_path))
    shortcut.TargetPath = str(pyw)
    shortcut.Arguments = f'"{entry}"'
    shortcut.WorkingDirectory = str(PROJECT_ROOT)
    shortcut.Description = "AI Right Click - Context-aware Windows assistant"
    shortcut.WindowStyle = 7  # Minimized / no console via pythonw
    shortcut.Save()
    return shortcut_path


def disable_startup(startup_dir: Path | None = None) -> None:
    """Remove the Windows Startup shortcut if present."""
    shortcut_path = get_startup_shortcut_path(startup_dir)
    if shortcut_path.is_file():
        shortcut_path.unlink()


def toggle_startup(startup_dir: Path | None = None) -> bool:
    """Toggle Windows Startup registration and return the new enabled state."""
    if is_startup_enabled(startup_dir):
        disable_startup(startup_dir)
        return False
    enable_startup(startup_dir)
    return True


def launch_silent(extra_args: list[str] | None = None) -> subprocess.Popen:
    """Spawn a detached windowless pythonw.exe instance of AI Right Click."""
    pyw = find_pythonw()
    entry = PROJECT_ROOT / "main.py"
    cmd = [str(pyw), str(entry), *(extra_args or [])]

    flags = (
        getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    )
    return subprocess.Popen(
        cmd,
        cwd=str(PROJECT_ROOT),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        close_fds=True,
    )
