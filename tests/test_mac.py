"""The macOS key and typing driver against the real window server.

Needs a Mac with a signed-in screen and the Accessibility permission for the program that runs
the tests. Events without this app's mark play the person at the keyboard.
"""
from __future__ import annotations

import subprocess
import sys
import textwrap
import time

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS only", allow_module_level=True)

import Quartz  # noqa: E402

from whistle import keyhook, mac, win32  # noqa: E402

if not mac.allowed():
    pytest.skip("this Mac does not let the tests use the keyboard (Accessibility)", allow_module_level=True)

WINDOW = textwrap.dedent("""
    import sys
    from PySide6.QtWidgets import QApplication, QPlainTextEdit
    app = QApplication(sys.argv)
    edit = QPlainTextEdit()
    edit.resize(500, 300)
    edit.textChanged.connect(lambda: open(sys.argv[1], "w", encoding="utf-8").write(edit.toPlainText()))
    edit.showFullScreen() if sys.argv[2:] == ["full"] else edit.show()
    edit.raise_(); edit.activateWindow()
    app.exec()
""")
RIGHT_COMMAND, F9 = 54, 101


def key(code: int, down: bool, flags: int = 0) -> None:
    event = Quartz.CGEventCreateKeyboardEvent(None, code, down)
    if code in (RIGHT_COMMAND, 59):
        Quartz.CGEventSetType(event, Quartz.kCGEventFlagsChanged)
        flags = Quartz.kCGEventFlagMaskCommand | 0x10 if down else 0
    Quartz.CGEventSetFlags(event, flags)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    time.sleep(0.05)


def until(condition, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        # the frontmost application is only renewed while this thread's run loop runs
        Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode, 0.02, False)
        if condition():
            return True
    return bool(condition())


@pytest.fixture
def editor(tmp_path, request):
    full = ["full"] if getattr(request, "param", False) else []
    file = tmp_path / "text.txt"
    file.write_text("", encoding="utf-8")
    process = subprocess.Popen([sys.executable, "-c", WINDOW, str(file), *full])
    api = win32._get_api()

    def ready() -> bool:
        window = api.foreground()
        return bool(window) and api.thread_process(window)[1] == process.pid

    try:
        if not until(ready, 20):
            pytest.fail(f"the test window did not come to the front (in front: {api.foreground()})")
        time.sleep(2.5 if full else 0.5)  # the way to full screen is animated
        yield lambda: file.read_text(encoding="utf-8")
    finally:
        process.kill()
        process.wait()


@pytest.mark.parametrize("text", ["Hello world, this is a test!", "Größe, Übung, süß: 5 € „ja“ – 😀 end",
                                  "میں کل دفتر آؤں گا، ٹھیک ہے؟ جی ہاں۔",
                                  "long " * 60 + "end"])
def test_text_arrives_unchanged(editor, text):
    win32.insert_text(text, win32.capture_target())
    assert until(lambda: editor() == text), editor()


@pytest.mark.parametrize(("spec", "code"), [("RightCmd", RIGHT_COMMAND), ("F9", F9)])
def test_a_single_key_reports_hold_and_release(spec, code):
    heard: list = []
    listener = keyhook.KeyHook(spec, lambda: heard.append("press"), lambda held: heard.append(held),
                               on_abort=lambda: heard.append("abort"))
    listener.start()
    try:
        key(code, True)
        time.sleep(0.4)
        key(code, False)
        assert until(lambda: len(heard) >= 2)
        assert heard[0] == "press" and 0.3 < heard[1] < 1.0
    finally:
        listener.stop()


def test_a_combination_is_heard(editor):
    heard: list = []
    listener = win32.GlobalHotkey("Ctrl+Alt+Space", lambda: heard.append("press"))
    listener.start()
    try:
        flags = Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskAlternate
        key(49, True, flags)
        key(49, False, flags)
        key(59, False)  # let go of Control and Alt
        assert until(lambda: heard == ["press"])
        assert editor() == ""
    finally:
        listener.stop()


def test_pasting_gives_the_pasteboard_back(editor):
    from AppKit import NSPasteboard

    from whistle import clipboard

    board = NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_("what I had copied", "public.utf8-plain-text")
    restore = clipboard.paste_text("Pasted: Größe", win32.capture_target())
    assert until(lambda: editor() == "Pasted: Größe"), editor()
    assert restore() is True
    assert board.stringForType_("public.utf8-plain-text") == "what I had copied"


def test_letters_have_key_codes():
    codes = mac._letters()
    assert codes[ord("V")] == 9 and len(set(codes.values())) >= 36


@pytest.fixture(scope="module")
def application():
    """Started like the app at login, without a window."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    until(application.processEvents, 0.5)
    mac.stay_behind(QTimer.singleShot)
    until(application.processEvents, 1.5)
    assert not mac.AppKit.NSApp.isActive()
    return application


@pytest.mark.parametrize("editor", [False, True], indirect=True)
def test_the_pill_shows_over_an_app_and_leaves_it_the_keyboard(application, editor):
    """Also over an app that fills the screen. Showing the pill must not make this app the active one:
    the text field would lose the keyboard and the dictation could not be written."""
    from whistle import ui

    target = win32.capture_target()
    pill = ui.Indicator()

    def on_screen() -> bool:
        application.processEvents()
        number = mac._native(int(pill.winId())).windowNumber()
        windows = Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, 0)
        return any(window[Quartz.kCGWindowNumber] == number for window in windows)

    try:
        for _again in range(2):
            pill.display("Listening", application.primaryScreen(), meter=True)
            assert until(on_screen)
            until(lambda: False, 1.0)
            assert on_screen() and win32.capture_target() == target
            pill.hide()
        win32.insert_text("still here", target)
        assert until(lambda: editor() == "still here"), editor()
    finally:
        pill.hide()
        pill.deleteLater()
