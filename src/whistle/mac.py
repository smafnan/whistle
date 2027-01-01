"""Keys, focus and typing on macOS: the counterparts of win32._Win32API and keyhook._HookAPI.

The rules that keep a dictation safe live in win32.py and keyhook.py and are the same on every
system; this module answers their questions through Quartz:

- One event tap sees the keyboard. It runs on a thread that does nothing else, because macOS
  makes every key wait for the tap's answer. Listeners get what concerns them through queues.
- Text is sent as keyboard events that carry the characters themselves, so the layout does not
  matter. Events of this app carry a mark and never count as a pressed shortcut.
- macOS asks the user before any of this works: Privacy & Security > Accessibility.

Keys are named by their Windows virtual-key codes everywhere in the app; _CODES translates.
"""
from __future__ import annotations

import ctypes
import queue
import threading
import time

import AppKit
import Quartz
from AppKit import NSWorkspace
from ApplicationServices import AXIsProcessTrustedWithOptions, kAXTrustedCheckOptionPrompt

from .win32 import (KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOD_ALT, MOD_CONTROL, MOD_SHIFT, WM_HOTKEY,
                    WM_QUIT, Hotkey, NativeError)
from .onecopy import lock_file

MARK = 0x57485354  # "WHST": set on every event this app posts
NOT_ALLOWED = ("macOS does not let Whistle use the keyboard yet. Open System Settings → Privacy & Security → "
               "Accessibility and switch Whistle on. If it is on already, switch it off and on again.")
# Virtual-key code: key code. Letters and digits come from the keyboard layout, see _letters().
_CODES = {
    0x08: 51, 0x09: 48, 0x0D: 36, 0x10: 56, 0x11: 59, 0x12: 58, 0x1B: 53, 0x20: 49, 0x21: 116, 0x22: 121,
    0x23: 119, 0x24: 115, 0x25: 123, 0x26: 126, 0x27: 124, 0x28: 125, 0x2D: 114, 0x2E: 117,
    0x5B: 55, 0x5C: 54, 0xA0: 56, 0xA1: 60, 0xA2: 59, 0xA3: 62, 0xA4: 58, 0xA5: 61,
    0x70: 122, 0x71: 120, 0x72: 99, 0x73: 118, 0x74: 96, 0x75: 97, 0x76: 98, 0x77: 100, 0x78: 101,
    0x79: 109, 0x7A: 103, 0x7B: 111, 0x7C: 105, 0x7D: 107, 0x7E: 113, 0x7F: 106, 0x80: 64, 0x81: 79,
    0x82: 80, 0x83: 90,
}
# Key code of a modifier: (its virtual-key code, the bit that says this very key is down).
_MODIFIERS = {59: (0xA2, 0x1), 56: (0xA0, 0x2), 60: (0xA1, 0x4), 55: (0x5B, 0x8), 54: (0x5C, 0x10),
              58: (0xA4, 0x20), 61: (0xA5, 0x40), 62: (0xA3, 0x2000)}
_FLAGS = {0x10: Quartz.kCGEventFlagMaskShift, 0x11: Quartz.kCGEventFlagMaskControl,
          0x12: Quartz.kCGEventFlagMaskAlternate, 0x5B: Quartz.kCGEventFlagMaskCommand}
_CHORD = sum(_FLAGS.values())
_US = {"A": 0, "S": 1, "D": 2, "F": 3, "H": 4, "G": 5, "Z": 6, "X": 7, "C": 8, "V": 9, "B": 11, "Q": 12,
       "W": 13, "E": 14, "R": 15, "Y": 16, "T": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23,
       "9": 25, "7": 26, "8": 28, "0": 29, "O": 31, "U": 32, "I": 34, "P": 35, "L": 37, "J": 38, "K": 40,
       "N": 45, "M": 46}


def _letters() -> dict[int, int]:
    """Virtual-key codes of letters and digits on the current layout (Y and Z swap on a German one)."""
    found = {ord(char): code for char, code in _US.items()}
    seen = set()
    for code in range(51):
        event = Quartz.CGEventCreateKeyboardEvent(None, code, True)
        Quartz.CGEventSetFlags(event, 0)
        _length, text = Quartz.CGEventKeyboardGetUnicodeString(event, 4, None, None)
        char = (text or "").upper()
        if char in _US and char not in seen:
            seen.add(char)
            found[ord(char)] = code
    return found


def _code(vkey: int, label: str = "") -> int:
    code = _CODES.get(vkey)
    if code is None:
        code = _letters().get(vkey)
    if code is None:
        raise NativeError(f"A Mac keyboard has no {label or 'such'} key. Choose another shortcut.")
    return code


def allowed(ask: bool = False) -> bool:
    """Whether the user lets this app see and send keys; `ask` shows the system's own question."""
    return bool(AXIsProcessTrustedWithOptions({kAXTrustedCheckOptionPrompt: ask}))


def _native(number: int):
    """The Cocoa window behind a Qt window; `number` is its winId() on a real Mac screen."""
    import objc

    view = objc.objc_object(c_void_p=ctypes.c_void_p(number))
    return view.window()


def float_over_apps(number: int) -> None:
    """Let the pill show above every app, also one that fills the screen, and never take the keyboard.

    Without this macOS keeps the pill out of the space of a full-screen app, and showing it makes this
    app the active one: the text field loses the keyboard in the middle of a dictation."""
    window = _native(number)
    window.setStyleMask_(window.styleMask() | AppKit.NSWindowStyleMaskNonactivatingPanel)
    window.setCollectionBehavior_(
        AppKit.NSWindowCollectionBehaviorCanJoinAllSpaces | AppKit.NSWindowCollectionBehaviorStationary
        | AppKit.NSWindowCollectionBehaviorIgnoresCycle | AppKit.NSWindowCollectionBehaviorFullScreenAuxiliary)
    window.setHidesOnDeactivate_(False)


def stay_behind(later) -> None:
    """After a start without a window, for example at login. macOS keeps the coming to the front that
    belongs to a start until the app shows its first window. That would be the pill of the first
    dictation, and the text field would lose the keyboard. So an unseen window takes it, while this app
    may not come to the front. `later(milliseconds, function)` runs the second half."""
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyProhibited)
    window = AppKit.NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
        ((0, 0), (1, 1)), AppKit.NSWindowStyleMaskNonactivatingPanel, AppKit.NSBackingStoreBuffered, False)
    window.setReleasedWhenClosed_(False)
    window.setAlphaValue_(0.0)
    window.setIgnoresMouseEvents_(True)
    window.orderFrontRegardless()

    def done() -> None:
        window.orderOut_(None)
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyRegular)

    later(700, done)


def tint_title_bar(number: int, red: float, green: float, blue: float, dark: bool) -> None:
    """A title bar in the colour of the page under it, with its name in readable letters."""
    window = _native(number)
    name = AppKit.NSAppearanceNameDarkAqua if dark else AppKit.NSAppearanceNameAqua
    window.setAppearance_(AppKit.NSAppearance.appearanceNamed_(name))
    window.setTitlebarAppearsTransparent_(True)
    window.setBackgroundColor_(AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(red, green, blue, 1.0))


class _Tap:
    """The one event tap. A listener is called as listener(code, vkey, up, repeat, flags, own) and
    returns True to keep the key from applications."""

    def __init__(self) -> None:
        self._listeners: list = []
        self._lock = threading.Lock()
        self._running = False
        self._port = None

    def add(self, listener) -> None:
        with self._lock:
            if not self._running:
                ready = threading.Event()
                problem: list[str] = []
                threading.Thread(target=self._run, args=(ready, problem), name="whistle-event-tap",
                                 daemon=True).start()
                if not ready.wait(5.0) or problem:
                    raise NativeError(problem[0] if problem else "macOS did not answer in time.")
                self._running = True
            self._listeners = [*self._listeners, listener]

    def remove(self, listener) -> None:
        with self._lock:
            self._listeners = [known for known in self._listeners if known is not listener]

    def _run(self, ready: threading.Event, problem: list[str]) -> None:
        kinds = (Quartz.kCGEventKeyDown, Quartz.kCGEventKeyUp, Quartz.kCGEventFlagsChanged)
        self._port = Quartz.CGEventTapCreate(
            Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap, Quartz.kCGEventTapOptionDefault,
            sum(Quartz.CGEventMaskBit(kind) for kind in kinds), self._event, None)
        if self._port is None:
            problem.append(NOT_ALLOWED)
            ready.set()
            return
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._port, 0)
        Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source, Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._port, True)
        ready.set()
        Quartz.CFRunLoopRun()

    def _event(self, _proxy, kind, event, _info):
        if kind in (Quartz.kCGEventTapDisabledByTimeout, Quartz.kCGEventTapDisabledByUserInput):
            Quartz.CGEventTapEnable(self._port, True)
            return event
        try:
            code = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventKeycode)
            flags = Quartz.CGEventGetFlags(event)
            own = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGEventSourceUserData) == MARK
            if kind == Quartz.kCGEventFlagsChanged:
                vkey, bit = _MODIFIERS.get(code, (0, 0))
                if not vkey:
                    return event  # Caps Lock and Fn
                up, repeat = not flags & bit, False
            else:
                vkey, up = 0, kind == Quartz.kCGEventKeyUp
                repeat = bool(Quartz.CGEventGetIntegerValueField(event, Quartz.kCGKeyboardEventAutorepeat))
            taken = [listener(code, vkey, up, repeat, flags, own) for listener in self._listeners]
            return None if any(taken) else event
        except Exception:
            return event  # never lose the user's key


_tap = _Tap()


class MacAPI:
    """What win32.py asks of the system, answered by Quartz."""

    def __init__(self) -> None:
        self._queues: dict[int, queue.Queue] = {}
        self._registered: dict[tuple[int, int], object] = {}
        self._files: dict[int, object] = {}

    # Windows and focus: macOS names windows; the field inside is not told apart ----------------

    def _described(self, options: int, number: int = 0) -> list:
        return list(Quartz.CGWindowListCopyWindowInfo(options, number) or ())

    def foreground(self) -> int:
        front = NSWorkspace.sharedWorkspace().frontmostApplication()
        if front is None:
            return 0
        pid = front.processIdentifier()
        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        for window in self._described(options):  # front to back
            if window.get(Quartz.kCGWindowOwnerPID) == pid and window.get(Quartz.kCGWindowLayer) == 0:
                return int(window[Quartz.kCGWindowNumber])
        return 0

    def root(self, hwnd: int) -> int:
        return hwnd

    def is_window(self, hwnd: int) -> bool:
        return bool(hwnd and self._described(Quartz.kCGWindowListOptionIncludingWindow, hwnd))

    def is_child(self, parent: int, child: int) -> bool:
        return False

    def thread_process(self, hwnd: int) -> tuple[int, int]:
        found = self._described(Quartz.kCGWindowListOptionIncludingWindow, hwnd)
        if not found:
            raise NativeError("The target window has closed.")
        return 1, int(found[0][Quartz.kCGWindowOwnerPID])

    def focused(self, thread_id: int) -> int:
        return 0

    def caret(self, thread_id: int) -> None:
        return None

    # Keys --------------------------------------------------------------------------------------

    def key_down(self, vkey: int) -> bool:
        state = Quartz.kCGEventSourceStateHIDSystemState
        if vkey in _FLAGS:
            return bool(Quartz.CGEventSourceFlagsState(state) & _FLAGS[vkey])
        return bool(Quartz.CGEventSourceKeyState(state, _code(vkey)))

    def modifiers_down(self) -> bool:
        return bool(Quartz.CGEventSourceFlagsState(Quartz.kCGEventSourceStateHIDSystemState) & _CHORD)

    def _post(self, code: int, up: bool, flags: int, text: str = "") -> None:
        event = Quartz.CGEventCreateKeyboardEvent(None, code, not up)
        if event is None:
            raise NativeError(NOT_ALLOWED)
        Quartz.CGEventSetFlags(event, flags)
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGEventSourceUserData, MARK)
        if text:
            Quartz.CGEventKeyboardSetUnicodeString(event, len(text.encode("utf-16-le")) // 2, text)
        Quartz.CGEventPost(Quartz.kCGSessionEventTap, event)

    def send_inputs(self, inputs) -> int:
        """Send a win32 INPUT array; returns how many of its events went out."""
        if not allowed():  # without it macOS drops the keys and reports nothing
            raise NativeError(NOT_ALLOWED)
        events = [(item.ki.wVk, item.ki.wScan, item.ki.dwFlags) for item in inputs]
        if events and events[0][2] & KEYEVENTF_UNICODE:
            units = [scan for _vkey, scan, flags in events if not flags & KEYEVENTF_KEYUP]
            text = b"".join(unit.to_bytes(2, "little") for unit in units).decode("utf-16-le")
            for start in range(0, len(text), 10):  # one event holds at most 20 UTF-16 units
                piece = text[start:start + 10]
                self._post(0, False, 0, piece)
                self._post(0, True, 0, piece)
                time.sleep(0.004)  # some programs drop events that arrive all at once
            return len(events)
        flags = 0
        for vkey, _scan, kind in events:
            up = bool(kind & KEYEVENTF_KEYUP)
            if vkey in _FLAGS:
                flags = flags & ~_FLAGS[vkey] if up else flags | _FLAGS[vkey]
            self._post(_code(vkey), up, flags)
            time.sleep(0.004)
        return len(events)

    def input_error(self) -> str:
        return "macOS refused the key"

    # Shortcuts -----------------------------------------------------------------------------------

    def prepare_queue(self) -> int:
        thread = threading.get_ident()
        self._queues[thread] = queue.Queue()
        return thread

    def register_hotkey(self, identifier: int, hotkey: Hotkey) -> None:
        wanted = _code(hotkey.vkey, hotkey.canonical)
        chord = sum(_FLAGS[vkey] for flag, vkey in ((MOD_CONTROL, 0x11), (MOD_ALT, 0x12), (MOD_SHIFT, 0x10))
                    if hotkey.modifiers & flag)
        messages = self._queues[threading.get_ident()]
        held = [False]

        def listen(code, _vkey, up, repeat, flags, own) -> bool:
            if own or code != wanted:
                return False
            if up:
                was, held[0] = held[0], False
                return was
            if held[0]:
                return True
            if repeat or flags & _CHORD != chord:
                return False
            held[0] = True
            messages.put((1, WM_HOTKEY, identifier))
            return True

        _tap.add(listen)
        self._registered[threading.get_ident(), identifier] = listen

    def unregister_hotkey(self, identifier: int) -> None:
        thread = threading.get_ident()
        listener = self._registered.pop((thread, identifier), None)
        if listener:
            _tap.remove(listener)
        self._queues.pop(thread, None)

    def get_message(self) -> tuple[int, int, int]:
        return self._queues[threading.get_ident()].get()

    def post_quit(self, thread_id: int) -> bool:
        messages = self._queues.get(thread_id)
        if messages is not None:
            messages.put((0, WM_QUIT, 0))
        return messages is not None

    # One copy at a time ----------------------------------------------------------------------------

    def create_mutex(self, name: str) -> tuple[int, bool]:
        return lock_file(name, self._files)

    def close_handle(self, handle: int) -> None:
        held = self._files.pop(handle, None)
        if held:
            held.close()


class MacHookAPI:
    """What keyhook.py asks of the system: every key event, for one key or to capture one."""

    def __init__(self, key=None) -> None:
        self._key = key
        self._messages: queue.Queue = queue.Queue()
        self._names = {code: vkey for vkey, code in {**_letters(), **_CODES}.items() if vkey not in _FLAGS}
        self._names.update({code: vkey for code, (vkey, _bit) in _MODIFIERS.items()})
        if key is not None:
            _code(key.vkey, key.canonical)

    def thread_id(self) -> int:
        return threading.get_ident()

    def install(self, callback) -> int:
        from .keyhook import KBDLLHOOKSTRUCT, LLKHF_INJECTED, LLKHF_UP

        def listen(code, _vkey, up, _repeat, _flags, own) -> bool:
            info = KBDLLHOOKSTRUCT(self._names.get(code, 0), 0,
                                   (LLKHF_UP if up else 0) | (LLKHF_INJECTED if own else 0), 0, 0)
            return bool(callback(0, 0, ctypes.pointer(info)))

        self._listener = listen
        _tap.add(listen)
        return 1

    def remove(self, handle: int) -> None:
        _tap.remove(self._listener)

    def call_next(self, code: int, wparam: int, lparam) -> int:
        return 0

    def start_timer(self, milliseconds: int) -> int:
        return 0  # the tap switches itself on again

    def stop_timer(self, timer: int) -> None:
        pass

    def next_message(self) -> int:
        return self._messages.get()

    def post_quit(self, thread_id: int) -> None:
        self._messages.put(WM_QUIT)
