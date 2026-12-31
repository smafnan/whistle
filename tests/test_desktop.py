"""What differs between the systems: folders, entries, the clipboard, the one-copy lock, bundled models."""
from __future__ import annotations

import plistlib
import sys

import pytest

from whistle import control, desktop, pasteboard, runtime, unix

not_windows = pytest.mark.skipif(sys.platform == "win32", reason="for macOS and Linux")


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    for name in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "APPIMAGE", "APPDIR"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.mark.parametrize("mac", [True, False])
def test_start_at_sign_in_belongs_to_this_copy(home, monkeypatch, mac):
    monkeypatch.setattr(unix, "MAC", mac)
    assert not unix.autostart_enabled(home)
    unix.set_autostart(True, home)
    assert unix.autostart_enabled(home)
    assert home in unix.autostart_file().parents
    monkeypatch.setattr(sys, "executable", "/somewhere/else/program")
    assert not unix.autostart_enabled(home)  # an entry of a copy in another place
    unix.set_autostart(False, home)
    unix.set_autostart(False, home)  # nothing left to remove is no error
    assert not unix.autostart_file().exists()


def test_the_sign_in_entry_of_a_mac_starts_hidden(home, monkeypatch):
    monkeypatch.setattr(unix, "MAC", True)
    unix.set_autostart(True, home)
    entry = plistlib.loads(unix.autostart_file().read_bytes())
    assert entry["RunAtLoad"] is True and entry["ProgramArguments"][-1] == "--hidden"


def test_an_appimage_is_started_by_its_own_file(home, monkeypatch):
    monkeypatch.setattr(unix, "MAC", False)
    assert not unix.has_menu_choice()  # a package brings its own entry
    monkeypatch.setenv("APPIMAGE", "/home/me/My Apps/100% $good.AppImage")
    assert unix.has_menu_choice()
    unix.set_menu(True, home)
    assert unix.menu_enabled(home)
    assert 'Exec="/home/me/My Apps/100%% \\\\$good.AppImage"\n' in unix.menu_file().read_text(encoding="utf-8")
    unix.set_menu(False, home)
    assert not unix.menu_enabled(home)


@pytest.mark.parametrize(("session", "display", "expected"), [
    ("wayland", "", True), ("x11", "", False), ("", "wayland-0", True), ("tty", "", False)])
def test_a_wayland_session_is_recognised(monkeypatch, session, display, expected):
    monkeypatch.setattr(desktop, "LINUX", True)
    monkeypatch.setenv("XDG_SESSION_TYPE", session)
    monkeypatch.setenv("WAYLAND_DISPLAY", display)
    assert desktop.wayland() is expected
    monkeypatch.setattr(desktop, "LINUX", False)
    assert desktop.wayland() is False


def test_the_shortcut_command_names_an_appimage(monkeypatch):
    monkeypatch.delenv("APPIMAGE", raising=False)
    assert desktop.command() == "whistle --toggle"
    monkeypatch.setenv("APPIMAGE", "/home/me/my apps/w.AppImage")
    assert desktop.command() == '"/home/me/my apps/w.AppImage" --toggle'


def test_programs_of_the_system_do_not_get_this_apps_libraries(monkeypatch):
    monkeypatch.setenv("LD_LIBRARY_PATH", "/tmp/_MEI/app")
    monkeypatch.setenv("LD_LIBRARY_PATH_ORIG", "/usr/local/lib")
    assert desktop.clean_environment()["LD_LIBRARY_PATH"] == "/usr/local/lib"
    monkeypatch.delenv("LD_LIBRARY_PATH_ORIG")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert "LD_LIBRARY_PATH" not in desktop.clean_environment()


class Board:
    def __init__(self):
        self.now, self.owner = "mine", "user"

    def save(self):
        return self.now

    def put(self, text):
        self.now, self.owner = text, "app"

    def ours(self):
        return self.owner == "app"

    def restore(self, kept):
        self.now, self.owner = kept, "user"


def test_pasting_gives_the_clipboard_back():
    board, seen = Board(), []
    restore = pasteboard.paste("dictated", lambda: seen.append(board.now), board)
    assert seen == ["dictated"]
    assert restore() is True and board.now == "mine"


def test_pasting_keeps_what_was_copied_meanwhile():
    board = Board()
    restore = pasteboard.paste("dictated", lambda: None, board)
    board.now, board.owner = "copied since", "user"
    assert restore() is False and board.now == "copied since"


def test_a_failed_paste_gives_the_clipboard_back_at_once():
    board = Board()

    def refuse():
        raise OSError("blocked")

    with pytest.raises(OSError):
        pasteboard.paste("dictated", refuse, board)
    assert board.now == "mine"


@not_windows
def test_bundled_models_appear_in_the_users_folder(tmp_path):
    first, second, root = tmp_path / "one", tmp_path / "two", tmp_path / "root"
    for bundle in (first, second):
        (bundle / "sub").mkdir(parents=True)
        (bundle / "a.bin").write_text(bundle.name)
        (bundle / "sub" / "b.bin").write_text(bundle.name)
    runtime.adopt_bundled_models(root, first)
    assert (root / "models" / "sub" / "b.bin").read_text() == "one"
    runtime.adopt_bundled_models(root, second)  # an AppImage is mounted elsewhere at each start
    assert (root / "models" / "a.bin").read_text() == "two"
    (root / "models" / "a.bin").unlink()
    (root / "models" / "a.bin").write_text("downloaded")
    runtime.adopt_bundled_models(root, first)
    assert (root / "models" / "a.bin").read_text() == "downloaded"
    assert (first / "a.bin").read_text() == "one"  # never written through


@not_windows
def test_one_copy_at_a_time(tmp_path, monkeypatch):
    from whistle.onecopy import lock_file

    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    held: dict = {}
    _handle, taken = lock_file("Local\\Test", held)
    assert not taken
    other, taken = lock_file("Local\\Test", held)
    assert taken
    for handle in list(held.values()):
        handle.close()
    _handle, taken = lock_file("Local\\Test", held)
    assert not taken


@not_windows
def test_a_socket_left_by_a_crash_counts_as_no_copy():
    import socket
    import tempfile

    with tempfile.TemporaryDirectory(dir="/tmp") as folder:  # a socket's path has to be short
        path = f"{folder}/left"
        left = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        left.bind(path)
        left.close()
        with pytest.raises(FileNotFoundError):
            control._open(path, "r+b")
