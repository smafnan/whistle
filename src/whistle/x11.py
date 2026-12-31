"""Keys, focus and typing on Linux with X11: the counterparts of win32._Win32API and keyhook._HookAPI.

The rules that keep a dictation safe (which window it belongs to, when to stop, what a held
key means) live in win32.py and keyhook.py and are the same on every system. This module only
answers their questions through the X server:

- A chord or a key such as F9 is grabbed (XGrabKey), so applications never see it.
- Right Ctrl, Right Shift and Right Alt are watched (RECORD extension), not grabbed, so that
  Right Ctrl+C keeps working. Keys this app sends itself are recognised and skipped.
- Text is sent as key presses (XTEST extension). A character the keyboard layout lacks is put
  on an unused key code first; those key codes are cleared again when the app ends.

Keys are named by their Windows virtual-key codes everywhere in the app; _KEYSYMS translates.
A Wayland session lets no application do any of this. See desktop.py for what happens there.
"""
from __future__ import annotations

import atexit
import ctypes
import os
import select
import threading
import time
from collections import deque

from Xlib import XK, X, display, error
from Xlib.ext import record, xtest
from Xlib.protocol import rq

from .onecopy import lock_file
from .win32 import (KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, MOD_ALT, MOD_CONTROL, MOD_SHIFT, WM_HOTKEY,
                    WM_QUIT, Hotkey, NativeError)

_SHIFT, _CONTROL, _ALT = ("Shift_L", "Shift_R"), ("Control_L", "Control_R"), ("Alt_L", "Alt_R")
_SUPER = ("Super_L", "Super_R")
_KEYSYMS: dict[int, tuple[str, ...]] = {
    0x08: ("BackSpace",), 0x09: ("Tab",), 0x0D: ("Return",), 0x10: _SHIFT, 0x11: _CONTROL, 0x12: _ALT,
    0x13: ("Pause",), 0x14: ("Caps_Lock",), 0x1B: ("Escape",), 0x20: ("space",),
    0x21: ("Prior",), 0x22: ("Next",), 0x23: ("End",), 0x24: ("Home",),
    0x25: ("Left",), 0x26: ("Up",), 0x27: ("Right",), 0x28: ("Down",),
    0x2D: ("Insert",), 0x2E: ("Delete",), 0x5B: ("Super_L",), 0x5C: ("Super_R",), 0x5D: ("Menu",),
    0x91: ("Scroll_Lock",), 0xA0: ("Shift_L",), 0xA1: ("Shift_R",), 0xA2: ("Control_L",),
    0xA3: ("Control_R",), 0xA4: ("Alt_L",), 0xA5: ("Alt_R", "ISO_Level3_Shift"),
    **{0x70 + number: (f"F{number + 1}",) for number in range(24)},
    **{ord(char): (char,) for char in "0123456789"},
    **{ord(char): (char.lower(),) for char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ"},
}
XK.load_keysym_group("xf86")
_LOCKS = (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask)  # Caps Lock and Num Lock change nothing
_CHORD = X.ShiftMask | X.ControlMask | X.Mod1Mask | X.Mod4Mask
SETTLE_SECONDS = 0.06  # applications re-read the keyboard after a character got a key code


def _keycodes(server, vkey: int) -> list[int]:
    codes = (server.keysym_to_keycode(XK.string_to_keysym(name)) for name in _KEYSYMS.get(vkey, ()))
    return [code for code in codes if code]


def _open_display():
    try:
        return display.Display()
    except Exception as exc:
        raise NativeError("No X11 display can be reached, so shortcuts and typing are not available.") from exc


def _character_keysym(char: str) -> int:
    point = ord(char)
    return point if 0x20 <= point <= 0x7E or 0xA0 <= point <= 0xFF else 0x01000000 | point


class _Sent:
    """Key events this app has sent and that the listener has not seen yet."""

    def __init__(self) -> None:
        self._waiting: deque = deque()
        self._lock = threading.Lock()

    def add(self, keycode: int, up: bool) -> None:
        with self._lock:
            self._waiting.append((keycode, up, time.monotonic() + 1.0))

    def take(self, keycode: int, up: bool) -> bool:
        with self._lock:
            now = time.monotonic()
            while self._waiting and self._waiting[0][2] < now:
                self._waiting.popleft()
            for item in self._waiting:
                if item[:2] == (keycode, up):
                    self._waiting.remove(item)
                    return True
        return False

    def forget(self) -> None:
        with self._lock:
            self._waiting.clear()


_sent = _Sent()


class _Grabs:
    """Keys taken from the X server for one listener thread, on that thread's own connection."""

    _every: list[_Grabs] = []  # while a grabbed key is held, the server reports all keys to its listener
    _every_lock = threading.Lock()

    def __init__(self) -> None:
        self.server = _open_display()
        self.root = self.server.screen().root
        self.keys: dict[int, tuple[int, int | None]] = {}  # identifier: (key code, modifiers or None for any)
        self.ready: deque = deque()  # (kind, identifier): "press", "release" or "quit"
        self._down: set[int] = set()
        self._wake_out, self._wake_in = os.pipe()
        with self._every_lock:
            self._every.append(self)

    def grab(self, identifier: int, vkey: int, modifiers: int | None, label: str) -> None:
        codes = _keycodes(self.server, vkey)
        if not codes:
            raise NativeError(f"This keyboard layout has no {label} key. Choose another shortcut.")
        refused = error.CatchError(error.BadAccess)
        for lock in ((X.AnyModifier,) if modifiers is None else [modifiers | extra for extra in _LOCKS]):
            self.root.grab_key(codes[0], lock, False, X.GrabModeAsync, X.GrabModeAsync, onerror=refused)
        self.server.sync()
        if refused.get_error():
            self.root.ungrab_key(codes[0], X.AnyModifier)
            self.server.sync()
            raise NativeError(f"{label} is already used by another program. Choose another shortcut.")
        self.keys[identifier] = (codes[0], modifiers)

    def ungrab(self, identifier: int) -> None:
        code, _modifiers = self.keys.pop(identifier, (0, 0))
        if code:
            self.root.ungrab_key(code, X.AnyModifier)
            self.server.sync()

    def post(self, kind: str, identifier: int = 0) -> None:
        self.ready.append((kind, identifier))
        try:
            os.write(self._wake_in, b"x")
        except OSError:
            pass  # closed meanwhile

    def _match(self, event) -> int | None:
        for identifier, (code, modifiers) in list(self.keys.items()):
            if code == event.detail and (modifiers is None or modifiers == event.state & _CHORD):
                return identifier
        return None

    def next(self) -> tuple[str, int]:
        """The next press, release or quit. Repeats of a held key are left out."""
        while True:
            if self.ready:
                return self.ready.popleft()
            if not self.server.pending_events():
                readable, _, _ = select.select([self.server.fileno(), self._wake_out], [], [])
                if self._wake_out in readable:
                    os.read(self._wake_out, 512)
                continue
            self._take(self.server.next_event())

    def _take(self, event) -> None:
        if event.type == X.KeyPress:
            if event.detail in self._down:
                return
            identifier = self._match(event)
            if identifier is not None:
                self._down.add(event.detail)
                self.ready.append(("press", identifier))
                return
            with self._every_lock:
                others = [grabs for grabs in self._every if grabs is not self]
            for grabs in others:
                identifier = grabs._match(event)
                if identifier is not None:
                    grabs.post("press", identifier)
        elif event.type == X.KeyRelease and event.detail in self._down:
            if not self.server.pending_events():
                select.select([self.server.fileno()], [], [], 0.004)
            if self.server.pending_events():
                following = self.server.next_event()
                if (following.type == X.KeyPress and following.detail == event.detail
                        and following.time - event.time < 3):
                    return  # the server's key repeat: up and down at the same moment
                self._down.discard(event.detail)
                self._released(event)
                self._take(following)
                return
            self._down.discard(event.detail)
            self._released(event)
        elif event.type == X.MappingNotify:
            self.server.refresh_keyboard_mapping(event)

    def _released(self, event) -> None:
        for identifier, (code, _modifiers) in self.keys.items():
            if code == event.detail:
                self.ready.append(("release", identifier))

    def close(self) -> None:
        with self._every_lock:
            if self in self._every:
                self._every.remove(self)
        for close in (self.server.close, lambda: os.close(self._wake_in), lambda: os.close(self._wake_out)):
            try:
                close()
            except Exception:
                pass


class X11API:
    """What win32.py asks of the system, answered by the X server."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._server = _open_display()
        if not self._server.query_extension("XTEST"):
            raise NativeError("This X server cannot type for other programs (the XTEST extension is missing).")
        self._root = self._server.screen().root
        self._active = self._server.intern_atom("_NET_ACTIVE_WINDOW")
        self._pid = self._server.intern_atom("_NET_WM_PID")
        self._listeners: dict[int, _Grabs] = {}
        self._borrowed: dict[str, int] = {}  # character: the unused key code it was put on
        self._spare: list[int] | None = None
        self._capitals = False  # Caps Lock was on when the layout was last read
        self._files: dict[int, object] = {}
        atexit.register(self._give_back)

    # Windows and focus -----------------------------------------------------------------------

    def _window(self, number: int):
        return self._server.create_resource_object("window", number)

    def foreground(self) -> int:
        with self._lock:
            found = self._root.get_full_property(self._active, X.AnyPropertyType)
            if found is not None and len(found.value) and found.value[0]:
                return int(found.value[0])
            return self._focus()  # a window manager that does not say which window is active

    def root(self, hwnd: int) -> int:
        return hwnd  # foreground() already names the top-level window

    def is_window(self, hwnd: int) -> bool:
        if not hwnd:
            return False
        with self._lock:
            try:
                self._window(hwnd).get_geometry()
                return True
            except error.XError:
                return False

    def is_child(self, parent: int, child: int) -> bool:
        with self._lock:
            try:
                while child and child != self._root.id:
                    if child == parent:
                        return True
                    above = self._window(child).query_tree().parent
                    child = above.id if above else 0
            except error.XError:
                pass
            return False

    def thread_process(self, hwnd: int) -> tuple[int, int]:
        with self._lock:
            try:
                found = self._window(hwnd).get_full_property(self._pid, X.AnyPropertyType)
            except error.XError as exc:
                raise NativeError("The target window has closed.") from exc
            return 1, int(found.value[0]) if found is not None and len(found.value) else 0

    def _focus(self) -> int:
        focus = self._server.get_input_focus().focus
        return 0 if isinstance(focus, int) or focus.id == self._root.id else int(focus.id)

    def focused(self, thread_id: int) -> int:
        """The window that receives keys; 0 when it is not part of the active one (its frame, for example)."""
        with self._lock:
            focus = self._focus()
            return focus if focus and self.is_child(self.foreground(), focus) else 0

    def caret(self, thread_id: int) -> None:
        return None  # X11 has no notion of a text cursor

    # Keys --------------------------------------------------------------------------------------

    def key_down(self, vkey: int) -> bool:
        with self._lock:
            pressed = self._server.query_keymap()
            return any(pressed[code // 8] & 1 << code % 8 for code in _keycodes(self._server, vkey))

    def modifiers_down(self) -> bool:
        return any(self.key_down(vkey) for vkey in (0x10, 0x11, 0x12, 0x5B, 0x5C))

    def _key(self, keycode: int, up: bool) -> None:
        _sent.add(keycode, up)
        xtest.fake_input(self._server, X.KeyRelease if up else X.KeyPress, keycode)

    def _on_layout(self) -> dict[str, tuple[int, bool]]:
        """Characters the current layout types with a key alone or with Shift."""
        state = self._root.query_pointer().mask
        column, capitals = 2 * (state >> 13 & 1), bool(state & X.LockMask)
        first = self._server.display.info.min_keycode
        rows = self._server.get_keyboard_mapping(first, self._server.display.info.max_keycode - first + 1)
        self._capitals = capitals
        found: dict[str, tuple[int, bool]] = {}
        borrowed = set(self._borrowed.values())
        spare = []
        for keycode, row in enumerate(rows, first):
            if keycode in borrowed:
                continue
            if not any(row):
                spare.append(keycode)
                continue
            for shifted in (False, True):
                keysym = row[column + shifted] if column + shifted < len(row) else 0
                if 0x20 <= keysym <= 0x7E or 0xA0 <= keysym <= 0xFF:
                    char = chr(keysym)
                elif 0x01000020 <= keysym <= 0x0110FFFF:
                    char = chr(keysym - 0x01000000)
                else:
                    continue
                if shifted and row[column] == keysym:
                    continue
                flip = capitals and char.lower() != char.upper()
                found.setdefault(char, (keycode, shifted != flip))
        if self._spare is None:
            self._spare = spare
        return found

    def _borrow(self, characters: list[str], keep: set[str]) -> None:
        """Put characters the layout lacks on unused key codes, all at once."""
        changed = False
        for char in characters:
            if char in self._borrowed:
                continue
            if self._spare:
                keycode = self._spare.pop()
            else:
                old = next((known for known in self._borrowed if known not in keep), None)
                if old is None:
                    raise NativeError("The keyboard has no unused key left for this text. Choose pasting under "
                                      "Settings → Output.")
                keycode = self._borrowed.pop(old)
            self._server.change_keyboard_mapping(keycode, [[_character_keysym(char)] * 4])
            self._borrowed[char] = keycode
            changed = True
        if changed:
            self._server.sync()
            time.sleep(SETTLE_SECONDS)

    def _give_back(self) -> None:
        try:
            for keycode in self._borrowed.values():
                self._server.change_keyboard_mapping(keycode, [[0] * 4])
            self._server.sync()
        except Exception:
            pass  # the session is ending
        self._borrowed.clear()

    def send_inputs(self, inputs) -> int:
        """Press the keys of a win32 INPUT array; returns how many of its events went out."""
        events = [(item.ki.wVk, item.ki.wScan, item.ki.dwFlags) for item in inputs]
        with self._lock:
            if events and events[0][2] & KEYEVENTF_UNICODE:
                units = [scan for _vkey, scan, flags in events if not flags & KEYEVENTF_KEYUP]
                self._type(b"".join(unit.to_bytes(2, "little") for unit in units).decode("utf-16-le"))
            else:
                for vkey, _scan, flags in events:
                    codes = _keycodes(self._server, vkey)
                    if not codes:
                        raise NativeError("This keyboard layout lacks a key that is needed to paste.")
                    self._key(codes[0], bool(flags & KEYEVENTF_KEYUP))
            self._server.sync()
        return len(events)

    def _type(self, text: str, caps_lock_seen: bool = False) -> None:
        layout = self._on_layout()
        wanted = list(dict.fromkeys(char for char in text if char not in layout))
        if self._capitals and not caps_lock_seen and any(char != char.upper() for char in wanted):
            # Caps Lock turns a borrowed letter into a capital, and Shift does not turn it back.
            self._tap_caps_lock()
            try:
                self._type(text, True)
            finally:
                self._tap_caps_lock()
            return
        # As many new characters at a time as there are unused keys.
        room = max(1, len(self._spare or ()) + len(self._borrowed))
        start = 0
        while start < len(text):
            piece, new = start, set()
            while piece < len(text) and (text[piece] in layout or text[piece] in new or len(new) < room):
                if text[piece] not in layout:
                    new.add(text[piece])
                piece += 1
            self._borrow([char for char in wanted if char in new], new)
            shift = _keycodes(self._server, 0xA0)[0]
            for number, char in enumerate(text[start:piece]):
                keycode, shifted = layout.get(char) or (self._borrowed[char], False)
                if shifted:
                    self._key(shift, False)
                self._key(keycode, False)
                self._key(keycode, True)
                if shifted:
                    self._key(shift, True)
                if number % 8 == 7:  # slower programs drop keys that arrive all at once
                    self._server.sync()
                    time.sleep(0.002)
            self._server.sync()
            start = piece
            if start < len(text):
                time.sleep(SETTLE_SECONDS)  # these keys are read before their codes change again

    def _tap_caps_lock(self) -> None:
        for code in list(self._server.keysym_to_keycodes(XK.XK_Caps_Lock))[:1]:
            self._key(code[0], False)
            self._key(code[0], True)
        self._server.sync()
        time.sleep(SETTLE_SECONDS)

    def input_error(self) -> str:
        return "the X server refused the key"

    # Shortcuts ---------------------------------------------------------------------------------

    def prepare_queue(self) -> int:
        thread = threading.get_ident()
        self._listeners[thread] = _Grabs()
        return thread

    def register_hotkey(self, identifier: int, hotkey: Hotkey) -> None:
        modifiers = sum(mask for flag, mask in ((MOD_CONTROL, X.ControlMask), (MOD_ALT, X.Mod1Mask),
                                                (MOD_SHIFT, X.ShiftMask)) if hotkey.modifiers & flag)
        self._listeners[threading.get_ident()].grab(identifier, hotkey.vkey, modifiers, hotkey.canonical)

    def unregister_hotkey(self, identifier: int) -> None:
        listener = self._listeners.pop(threading.get_ident(), None)
        if listener:
            listener.ungrab(identifier)
            listener.close()

    def get_message(self) -> tuple[int, int, int]:
        while True:
            kind, identifier = self._listeners[threading.get_ident()].next()
            if kind == "quit":
                return 0, WM_QUIT, 0
            if kind == "press":
                return 1, WM_HOTKEY, identifier

    def post_quit(self, thread_id: int) -> bool:
        listener = self._listeners.get(thread_id)
        if listener:
            listener.post("quit")
        return listener is not None

    # One copy at a time --------------------------------------------------------------------------

    def create_mutex(self, name: str) -> tuple[int, bool]:
        return lock_file(name, self._files)

    def close_handle(self, handle: int) -> None:
        held = self._files.pop(handle, None)
        if held:
            held.close()


class X11HookAPI:
    """What keyhook.py asks of the system: every event of one key, or of all keys to capture one."""

    def __init__(self, key=None) -> None:
        self._key = key
        self._watch = key is not None and key.modifier  # seen but not taken
        self._callback = None
        self._context = None
        self._grabs: _Grabs | None = None
        self._server = None
        self._quit = threading.Event()

    def thread_id(self) -> int:
        return threading.get_ident()

    def install(self, callback) -> int:
        self._callback = callback
        if self._watch:
            _sent.forget()  # sent while nobody listened: nothing will ever take these off the list
            self._server = _open_display()
            if not self._server.has_extension("RECORD"):
                raise NativeError("This X server does not report a single modifier key (the RECORD extension "
                                  "is missing). Choose F9 or a combination such as Ctrl+Alt+Space.")
            self._names = {code: vkey for vkey in (0xA1, 0xA3, 0xA5) for code in _keycodes(self._server, vkey)}
            nothing = (0, 0)
            self._context = self._server.record_create_context(0, [record.AllClients], [{
                "core_requests": nothing, "core_replies": nothing, "ext_requests": (0, 0, 0, 0),
                "ext_replies": (0, 0, 0, 0), "delivered_events": nothing,
                "device_events": (X.KeyPress, X.KeyRelease), "errors": nothing,
                "client_started": False, "client_died": False}])
            self._server.sync()
        else:
            self._grabs = _Grabs()
            if self._key is not None:
                self._grabs.grab(1, self._key.vkey, None, self._key.canonical)
            elif self._grabs.root.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime):
                raise NativeError("Another program holds the keyboard. Close its menu and try again.")
        return 1

    def remove(self, handle: int) -> None:
        if self._context is not None:
            self._server.record_free_context(self._context)
            self._context = None
            self._server.close()
        if self._grabs is not None:
            self._grabs.close()
            self._grabs = None

    def call_next(self, code: int, wparam: int, lparam) -> int:
        return 0

    def start_timer(self, milliseconds: int) -> int:
        return 0  # the X server never drops a listener

    def stop_timer(self, timer: int) -> None:
        pass

    def _tell(self, vkey: int, up: bool, injected: bool) -> None:
        from .keyhook import KBDLLHOOKSTRUCT, LLKHF_INJECTED, LLKHF_UP

        info = KBDLLHOOKSTRUCT(vkey, 0, (LLKHF_UP if up else 0) | (LLKHF_INJECTED if injected else 0), 0, 0)
        self._callback(0, 0, ctypes.pointer(info))

    def _recorded(self, reply) -> None:
        if reply.category != record.FromServer or reply.client_swapped:
            return
        data = reply.data
        while len(data):
            event, data = rq.EventField(None).parse_binary_value(data, self._server.display, None, None)
            if event.type in (X.KeyPress, X.KeyRelease):
                up = event.type == X.KeyRelease
                self._tell(self._names.get(event.detail, 0), up, _sent.take(event.detail, up))

    def next_message(self) -> int:
        if self._watch:
            if not self._quit.is_set():
                self._server.record_enable_context(self._context, self._recorded)  # until post_quit
            return WM_QUIT
        if self._key is not None:
            kind, _identifier = self._grabs.next()
            if kind != "quit":
                self._tell(self._key.vkey, kind == "release", False)
                return 0
            return WM_QUIT
        # Capture: the keyboard is ours until one key was pressed.
        grabs = self._grabs
        while not grabs.ready:
            select.select([grabs.server.fileno(), grabs._wake_out], [], [], 0.2)
            while grabs.server.pending_events():
                event = grabs.server.next_event()
                if event.type == X.KeyPress:
                    names = {code: vkey for vkey in sorted(_KEYSYMS, reverse=True)
                             for code in _keycodes(grabs.server, vkey)}
                    self._tell(names.get(event.detail, 0), False, False)
        grabs.server.ungrab_keyboard(X.CurrentTime)
        grabs.server.sync()
        return WM_QUIT

    def post_quit(self, thread_id: int) -> None:
        self._quit.set()
        if self._watch and self._context is not None:
            other = _open_display()  # the listener's own connection is busy listening
            try:
                other.record_disable_context(self._context)
                other.sync()
            finally:
                other.close()
        elif self._grabs is not None:
            self._grabs.post("quit")
