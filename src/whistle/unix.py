"""Start at sign-in, menu entry, muting and sounds on Linux and macOS (system.py has Windows)."""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from .desktop import MAC, clean_environment

LABEL = "whistle"


def _run(*command: str) -> str:
    done = subprocess.run(command, capture_output=True, text=True, timeout=3, env=clean_environment())
    if done.returncode:
        raise OSError(f"{command[0]} failed ({done.returncode}).")
    return done.stdout.strip()


# Start at sign-in and menu entry ------------------------------------------------------------------

def program(root: Path) -> list[str]:
    """What starts this copy. An AppImage is started by its own file, not by the program inside it."""
    if os.environ.get("APPIMAGE"):
        return [os.environ["APPIMAGE"]]
    if getattr(sys, "frozen", False):
        return [sys.executable]
    return [sys.executable, "-m", "whistle"]


def _config() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME", "")
    return Path(base) if os.path.isabs(base) else Path.home() / ".config"


def _data() -> Path:
    base = os.environ.get("XDG_DATA_HOME", "")
    return Path(base) if os.path.isabs(base) else Path.home() / ".local" / "share"


def autostart_file() -> Path:
    if MAC:
        return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    return _config() / "autostart" / f"{LABEL}.desktop"


def _quoted(argument: str) -> str:
    """One argument of an Exec line, as the desktop entry specification wants it."""
    for char in '\\"`$':
        argument = argument.replace(char, "\\" + char)
    return '"' + argument.replace("\\", "\\\\").replace("%", "%%") + '"'


def _entry(arguments: list[str], icon: str = LABEL) -> str:
    return ("[Desktop Entry]\nType=Application\nName=Whistle\nComment=Dictate into any text field with one key\n"
            f"Exec={' '.join(_quoted(argument) for argument in arguments)}\nIcon={icon}\nTerminal=false\n"
            "Categories=Utility;AudioVideo;\nStartupNotify=false\n")


def _autostart_content(root: Path) -> bytes:
    arguments = [*program(root), "--hidden"]
    if MAC:
        return plistlib.dumps({"Label": LABEL, "ProgramArguments": arguments, "RunAtLoad": True,
                               "ProcessType": "Interactive"})
    return _entry(arguments).encode("utf-8")


def autostart_enabled(root: Path) -> bool:
    """Whether this copy (not one in another place) starts at sign-in."""
    try:
        return autostart_file().read_bytes() == _autostart_content(root)
    except OSError:
        return False


def set_autostart(enabled: bool, root: Path) -> None:
    path = autostart_file()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_autostart_content(root))
    else:
        path.unlink(missing_ok=True)


def menu_file() -> Path:
    return _data() / "applications" / f"{LABEL}.desktop"


def has_menu_choice() -> bool:
    """Only an AppImage needs an entry of its own: a package installs one, and a Mac has Applications."""
    return not MAC and bool(os.environ.get("APPIMAGE"))


def menu_enabled(root: Path) -> bool:
    try:
        return f"Exec={_quoted(program(root)[0])}" in menu_file().read_text(encoding="utf-8")
    except OSError:
        return False


def set_menu(enabled: bool, root: Path) -> None:
    path = menu_file()
    if not enabled:
        path.unlink(missing_ok=True)
        return
    picture = _data() / "icons" / "hicolor" / "256x256" / "apps" / f"{LABEL}.png"
    source = Path(os.environ.get("APPDIR", "")) / f"{LABEL}.png"
    if source.is_file():
        picture.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, picture)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_entry(program(root), str(picture) if picture.is_file() else LABEL), encoding="utf-8")


# Sound --------------------------------------------------------------------------------------------

def speakers_muted() -> bool:
    if MAC:
        return _run("osascript", "-e", "output muted of (get volume settings)") == "true"
    return _run("pactl", "get-sink-mute", "@DEFAULT_SINK@").rstrip().endswith("yes")


def set_speakers_muted(muted: bool) -> None:
    if MAC:
        _run("osascript", "-e", f"set volume output muted {'true' if muted else 'false'}")
    else:
        _run("pactl", "set-sink-mute", "@DEFAULT_SINK@", "1" if muted else "0")


def play(path: Path) -> None:
    """Start playing a WAV file and return at once."""
    for name in (("afplay",) if MAC else ("pw-play", "paplay", "aplay")):
        found = shutil.which(name)
        if found:
            subprocess.Popen([found, str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, env=clean_environment(), start_new_session=True)
            return


def animations() -> bool:
    """False when the user asked the system for less motion."""
    try:
        if MAC:
            from AppKit import NSWorkspace

            return not NSWorkspace.sharedWorkspace().accessibilityDisplayShouldReduceMotion()
        if shutil.which("gsettings"):
            return _run("gsettings", "get", "org.gnome.desktop.interface", "enable-animations") != "false"
    except Exception:
        pass
    return True


def dark() -> bool:
    """Whether the desktop is set to dark, as Qt reads it; dark also when it does not say."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    if QGuiApplication.instance() is None:
        return True
    return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
