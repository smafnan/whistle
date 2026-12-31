"""What differs between Windows, macOS and Linux, in one place: names, keys, folders.

How keys are read and text is typed is in win32.py and keyhook.py (the rules, and Windows
itself), x11.py (Linux) and mac.py. Entries such as the start at sign-in are in system.py
(Windows) and unix.py.

A Wayland session (the default of most Linux desktops) lets no application watch the keyboard
or type into another one. Whistle then works through what the desktop offers: a shortcut the
user makes in the system settings runs `whistle --toggle`, and the text goes to the clipboard.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

WINDOWS, MAC = sys.platform == "win32", sys.platform == "darwin"
LINUX = not WINDOWS and not MAC
NAME = "Windows" if WINDOWS else "macOS" if MAC else "Linux"
PC = "Mac" if MAC else "PC"  # what people call the computer

# The key a new copy listens to. A MacBook has no right Ctrl key.
DEFAULT_HOTKEY = "RightCmd" if MAC else "RightCtrl"
COMMAND = "Cmd" if MAC else "Ctrl"  # the key of everyday shortcuts such as paste
TRAY = "menu bar" if MAC else "tray"
SETTINGS = "System Settings" if MAC else "the system settings" if LINUX else "Windows Settings"


MATCH = f"Match {NAME}" if not LINUX else "Match the desktop"
AUTOSTART = "Start with Windows, in the tray" if WINDOWS else f"Start when I sign in, in the {TRAY}"
GOOD_KEYS = "Right Cmd, Right Alt or an F-key" if MAC else "Right Ctrl, Caps Lock, Pause, the Menu key or an F-key"
PRIVATE_PASTE = ("kept out of Windows clipboard history" if WINDOWS else "marked as private for clipboard managers")
BLOCKED = ("Windows blocked simulated input here; security software can do that." if WINDOWS else
           "Allow Whistle under System Settings > Privacy & Security > Accessibility." if MAC else
           "This desktop does not let apps type into others.")


def wayland() -> bool:
    """A session in which applications may neither watch the keyboard nor type for others."""
    return LINUX and (os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
                      or bool(os.environ.get("WAYLAND_DISPLAY")))


def has_tray() -> bool:
    """Some Linux desktops show no tray icons; the window then stays the way to the app."""
    if WINDOWS or MAC:
        return True
    from PySide6.QtWidgets import QSystemTrayIcon

    return QSystemTrayIcon.isSystemTrayAvailable()


def closing() -> tuple[str, str]:
    """What closing the window does, in full and in short."""
    if not has_tray():
        return "Closing this window quits Whistle. Minimize it to go on dictating.", "Closing this window quits Whistle."
    return (f"Closing this window keeps dictation in the {TRAY}. Use the {TRAY} menu to quit.",
            f"Closing this window keeps dictation in the {TRAY}.")


WAYLAND_TITLE = "One step in your system settings"
WAYLAND_STEP = ("This desktop runs on Wayland, where no app may listen for a key by itself. Make a keyboard "
                "shortcut in your system settings that runs:  {command}  Press it to start dictating and again "
                "to finish. The text is then on the clipboard: press Ctrl+V where you want it.")


class NoListener:
    """Stands where a key listener would be, on a desktop that allows none."""

    spec = ""

    def start(self) -> None: ...

    def stop(self) -> None: ...


def command() -> str:
    """What a shortcut in the system settings has to run to start and stop a dictation."""
    image = os.environ.get("APPIMAGE")
    if image:
        return f'"{image}" --toggle' if " " in image else f"{image} --toggle"
    return "whistle --toggle"


def data_directory() -> Path | None:
    """Where a packaged copy keeps settings and models on macOS and Linux: its own folder cannot be
    written to there. None on Windows, where both stay beside the program."""
    if MAC:
        return Path.home() / "Library" / "Application Support" / "Whistle"
    if LINUX:
        base = os.environ.get("XDG_DATA_HOME", "")
        return (Path(base) if os.path.isabs(base) else Path.home() / ".local" / "share") / "whistle"
    return None


def clean_environment() -> dict[str, str]:
    """The environment for programs of the system: without the library path of the packaged app."""
    environment = dict(os.environ)
    for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        original = environment.pop(f"{name}_ORIG", None)
        if original is not None:
            environment[name] = original
        elif getattr(sys, "frozen", False):
            environment.pop(name, None)
    return environment
