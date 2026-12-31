"""Pasting on Linux and macOS: clipboard.paste_text for systems without the Win32 clipboard.

The same promises as on Windows: the focus is checked before the clipboard changes, the text is
marked as private for clipboard managers that respect it, and what was on the clipboard comes
back afterwards, unless something else was copied in between. Call it on the UI thread.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QMimeData
from PySide6.QtGui import QGuiApplication

from .desktop import MAC


class QtBoard:
    """The X11 or Wayland clipboard, through Qt: this app hands the text out while it owns it."""

    def save(self):
        kept = QMimeData()
        source = QGuiApplication.clipboard().mimeData()
        for kind in source.formats() if source is not None else ():
            kept.setData(kind, source.data(kind))
        return kept

    def put(self, text: str) -> None:
        data = QMimeData()
        data.setText(text)
        data.setData("x-kde-passwordManagerHint", b"secret")  # Klipper and others then keep no copy
        QGuiApplication.clipboard().setMimeData(data)

    def ours(self) -> bool:
        return QGuiApplication.clipboard().ownsClipboard()

    def restore(self, kept) -> None:
        if kept.formats():
            QGuiApplication.clipboard().setMimeData(kept)
        else:
            QGuiApplication.clipboard().clear()


class MacBoard:
    """The macOS pasteboard, with every type of every item."""

    def __init__(self) -> None:
        from AppKit import NSPasteboard

        self._board = NSPasteboard.generalPasteboard()
        self._count = -1

    def save(self):
        return [[(kind, item.dataForType_(kind)) for kind in item.types()]
                for item in self._board.pasteboardItems() or ()]

    def put(self, text: str) -> None:
        self._board.clearContents()
        self._board.setString_forType_(text, "public.utf8-plain-text")
        for kind in ("org.nspasteboard.ConcealedType", "org.nspasteboard.TransientType"):
            self._board.setString_forType_("", kind)
        self._count = self._board.changeCount()

    def ours(self) -> bool:
        return self._board.changeCount() == self._count

    def restore(self, kept) -> None:
        from AppKit import NSPasteboardItem

        items = []
        for types in kept:
            item = NSPasteboardItem.alloc().init()
            for kind, data in types:
                if data is not None:
                    item.setData_forType_(data, kind)
            items.append(item)
        self._board.clearContents()
        if items:
            self._board.writeObjects_(items)


def paste(text: str, press: Callable[[], None], board=None) -> Callable[[], bool]:
    """Put `text` on the clipboard and `press` the paste keys; returns restore() to call a little later."""
    board = board or (MacBoard() if MAC else QtBoard())
    kept = board.save()
    board.put(text)
    try:
        press()
    except Exception:
        board.restore(kept)  # never leave the dictation in place of the user's clipboard
        raise

    def restore() -> bool:
        if not board.ours():
            return False
        board.restore(kept)
        return True

    return restore
