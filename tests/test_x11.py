"""The Linux key and typing driver against a real X server (Xvfb is enough) and a real window.

Runs where DISPLAY and xdotool are available, for example:
    xvfb-run -s "-screen 0 1280x800x24" sh -c "openbox & sleep 1; pytest tests/test_x11.py"
xdotool plays the person at the keyboard: to the driver its keys look like a hardware keyboard's.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import textwrap
import time

import pytest

if not (sys.platform.startswith("linux") and os.environ.get("DISPLAY") and shutil.which("xdotool")):
    pytest.skip("needs an X server and xdotool", allow_module_level=True)

from whistle import clipboard, keyhook, win32  # noqa: E402

WINDOW = textwrap.dedent("""
    import sys
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    from PySide6.QtCore import QTimer
    app = QApplication(sys.argv)
    edit = QPlainTextEdit()
    edit.setWindowTitle(sys.argv[1])
    edit.resize(500, 300)
    edit.textChanged.connect(lambda: open(sys.argv[2], "w", encoding="utf-8").write(edit.toPlainText()))
    edit.show()
    app.exec()
""")


def keys(*arguments: str) -> None:
    subprocess.run(["xdotool", *arguments], check=True)


def until(condition, seconds: float = 4.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return bool(condition())


class Editor:
    def __init__(self, folder, name: str):
        self.file, self.name = folder / f"{name}.txt", name
        self.file.write_text("", encoding="utf-8")
        environment = {**os.environ, "QT_QPA_PLATFORM": "xcb"}
        self.process = subprocess.Popen([sys.executable, "-c", WINDOW, name, str(self.file)], env=environment)
        found = subprocess.run(["xdotool", "search", "--sync", "--onlyvisible", "--name", f"^{name}$"],
                               capture_output=True, text=True, timeout=20, check=True)
        self.window = int(found.stdout.split()[0])
        self.focus()

    def focus(self) -> None:
        keys("windowactivate", "--sync", str(self.window))
        time.sleep(0.2)

    def about(self) -> str:
        """What arrived and which window had the keyboard, for a test that failed."""
        focused = subprocess.run(["xdotool", "getwindowfocus"], capture_output=True, text=True).stdout.strip()
        return f"text {self.text!r}, focus {focused}, this window {self.window}, running {self.process.poll() is None}"

    @property
    def text(self) -> str:
        return self.file.read_text(encoding="utf-8")

    def close(self) -> None:
        self.process.kill()
        self.process.wait()


@pytest.fixture
def editor(tmp_path):
    window = Editor(tmp_path, "whistle-target")
    yield window
    window.close()


def listen(kind, spec, **options):
    heard: list = []
    if kind is keyhook.KeyHook:
        options["on_abort"] = lambda: heard.append("abort")
    listener = kind(spec, lambda: heard.append("press"), lambda held: heard.append(("release", held)), **options)
    listener.start()
    return listener, heard


def names(heard) -> list[str]:
    return [item if isinstance(item, str) else item[0] for item in heard]


@pytest.mark.parametrize("text", [
    "Hello world, this is a test. 100% (really)!",
    "Größe, Übung, süß, Straße: für 5 € „zitiert“ – ja…",
    "Zażółć gęślą jaźń, français, ¿señor?",
    "Smile 😀 now",
    "میں کل دفتر آؤں گا، ٹھیک ہے؟ جی ہاں۔",
    "x" * 400 + " end",
])
def test_text_arrives_unchanged(editor, text):
    win32.insert_text(text, win32.capture_target())
    assert until(lambda: editor.text == text), editor.about()


def test_caps_lock_does_not_change_the_text(editor):
    keys("key", "Caps_Lock")
    try:
        win32.insert_text("Mixed CASE äÄ łŁ €", win32.capture_target())
        assert until(lambda: editor.text == "Mixed CASE äÄ łŁ €"), editor.about()
    finally:
        keys("key", "Caps_Lock")


def test_typing_stops_when_another_window_has_the_keyboard(editor, tmp_path):
    target = win32.capture_target()
    other = Editor(tmp_path, "whistle-other")
    try:
        with pytest.raises(win32.NativeError, match="active window changed"):
            win32.insert_text("private", target)
        time.sleep(0.2)
        assert (editor.text, other.text) == ("", "")
    finally:
        other.close()


def test_right_ctrl_reports_hold_and_release(editor):
    listener, heard = listen(keyhook.KeyHook, "RightCtrl")
    try:
        keys("keydown", "Control_R")
        time.sleep(0.5)
        keys("keyup", "Control_R")
        assert until(lambda: len(heard) >= 2)
        assert names(heard) == ["press", "release"] and 0.4 < heard[1][1] < 0.9
    finally:
        listener.stop()


def test_right_ctrl_with_another_key_is_that_shortcut(editor):
    win32.insert_text("abc", win32.capture_target())
    assert until(lambda: editor.text == "abc")
    listener, heard = listen(keyhook.KeyHook, "RightCtrl")
    try:
        keys("keydown", "Control_R", "key", "a", "keyup", "Control_R", "key", "BackSpace")
        assert until(lambda: editor.text == "")  # select all still reached the window
        assert names(heard) == ["press", "abort"]
    finally:
        listener.stop()


def test_own_typing_never_looks_like_a_key_of_the_user(editor):
    listener, heard = listen(keyhook.KeyHook, "RightCtrl")
    try:
        keys("keydown", "Control_R")
        assert until(lambda: heard)
        win32._get_api().send_inputs(win32._build_inputs(next(win32._unicode_chunks("b"))))
        time.sleep(0.2)
        keys("keyup", "Control_R")
        assert until(lambda: len(heard) >= 2)
        assert names(heard) == ["press", "release"]
    finally:
        listener.stop()


@pytest.mark.parametrize(("spec", "pressed"), [("F9", ["F9"]), ("Ctrl+Alt+Space", ["Control_L", "Alt_L", "space"])])
def test_a_held_shortcut_fires_once_and_is_kept_from_the_window(editor, spec, pressed):
    kind = win32.GlobalHotkey if "+" in spec else keyhook.KeyHook
    listener, heard = listen(kind, spec)
    try:
        for key in pressed:
            keys("keydown", key)
        time.sleep(1.2)  # long enough for the key to repeat
        for key in reversed(pressed):
            keys("keyup", key)
        assert until(lambda: len(heard) >= 2)
        time.sleep(0.3)
        assert names(heard) == ["press", "release"] and 1.0 < heard[1][1] < 1.8
        assert editor.text == ""
        for key in pressed:  # and it works a second time, for a short tap
            keys("keydown", key)
        for key in reversed(pressed):
            keys("keyup", key)
        assert until(lambda: len(heard) >= 4)
        assert names(heard) == ["press", "release"] * 2
    finally:
        listener.stop()


def test_escape_is_heard_while_a_function_key_is_held_and_free_afterwards(editor):
    hold, _heard = listen(keyhook.KeyHook, "F9")
    escape, cancelled = listen(win32.GlobalHotkey, "Escape", identifier=2, allow_bare=True)
    try:
        keys("keydown", "F9")
        time.sleep(0.1)
        keys("key", "Escape")
        assert until(lambda: cancelled)
        keys("keyup", "F9")
    finally:
        hold.stop()
        escape.stop()
    again, _ = listen(win32.GlobalHotkey, "Escape", allow_bare=True)  # nothing of the first one is left
    again.stop()


def test_a_shortcut_that_is_taken_is_refused(editor):
    first, _ = listen(keyhook.KeyHook, "F8")
    second = keyhook.KeyHook("F8", lambda: None)
    try:
        with pytest.raises(win32.NativeError, match="already used"):
            second.start()
    finally:
        second.stop()
        first.stop()


def test_capture_takes_the_next_key(editor):
    import threading

    timer = threading.Timer(0.6, lambda: keys("key", "F7"))
    timer.start()
    assert keyhook.capture_key(4.0) == 0x76
    timer.join()
    assert keyhook.capture_key(0.4) is None


def test_paste_gives_the_clipboard_back(editor):
    from PySide6.QtWidgets import QApplication

    if QApplication.platformName() != "xcb" if QApplication.instance() else os.environ.get("QT_QPA_PLATFORM") != "xcb":
        pytest.skip("run this file by itself with QT_QPA_PLATFORM=xcb")
    application = QApplication.instance() or QApplication([])
    QApplication.clipboard().setText("what I had copied")
    application.processEvents()
    editor.focus()
    restore = clipboard.paste_text("Pasted: Größe 😀", win32.capture_target())

    def pasted() -> bool:
        application.processEvents()
        return editor.text == "Pasted: Größe 😀"

    assert until(pasted), editor.about()
    assert restore() is True
    assert QApplication.clipboard().text() == "what I had copied"


def test_one_copy_at_a_time():
    name = "Local\\WhistleTest.Once"
    with win32.SingleInstance(name):
        with pytest.raises(win32.NativeError, match="already running"):
            win32.SingleInstance(name).__enter__()
    with win32.SingleInstance(name):
        pass
