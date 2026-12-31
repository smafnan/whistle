"""Pipes: the window is one calm surface, and the voice plays it.

A whistle is an open pipe. The page is porcelain by day and graphite by night, and words stand on it
flush. Beside them the surface is made of round open pipes (pipework.py). While the microphone is on
they rise with the voice in rings that run outwards from the middle, and the mouths that sound shine
from inside, so the last moments of speech stand in the page as a landscape. When the dictation is
over that landscape sinks but does not vanish: until the next one the page keeps the imprint of
what was said.

Everything that can be used is made the same way: a button or a key stands a little above the page
and gives when it is pressed. One colour, the cyan of cold air, marks sound and the main action.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPixmap

from .. import motion, theme
from . import base, kit, pipework
from .base import Design, Facts, NavLook, PillFacts, PillLook, Scene

T = kit.FIGTREE
ACTION, ACTION_PRESSED, ACTION_SIDE = "#00779A", "#005C78", "#004A60"  # the main action, with white words on it
RECORDING = "#F0384B"

DARK = theme.Palette("dark", window="#0C0F13", surface="#14181E", raised="#1E242C", sunken="#090B0F",
                     border="#262D37", border_strong="#4C5868", text="#F0F4F7", muted="#B3BDC9", faint="#919CAB",
                     accent="#6FD9F0", accent_hover="#9BE6F6", accent_text="#04161C", accent_soft="#113340",
                     success="#6BDD9A", warning="#F2B36B", danger="#FF8592")
LIGHT = theme.Palette("light", window="#F4F7F9", surface="#FFFFFF", raised="#E7ECF1", sunken="#E9EEF3",
                      border="#D9E0E8", border_strong="#A3AFBE", text="#1A2026", muted="#47525E", faint="#55616F",
                      accent="#006C8C", accent_hover="#005A75", accent_text="#FFFFFF", accent_soft="#DAF1F7",
                      success="#0B6B46", warning="#8A4700", danger="#BE1F39")
MARGIN, COLUMN = 36, 1160   # what stays free beside the words, and how wide they may run in a very wide window
SPEED = 250.0               # how fast a wave runs outwards, in pixels a second
STEPS = 60                  # samples of the voice kept for each second
TALL = 66.0                 # the highest a pipe rises
CLOSING = ("Closing this window keeps dictation in the tray. Use the tray menu to quit.",
           "Closing this window keeps dictation in the tray.")
HEADS = {"loading": "Getting ready", "listening": "Listening", "handsfree": "Hands-free", "working": "Writing",
         "problem": "That did not work"}


def _side(width: float) -> float:
    return max(float(MARGIN), (width - COLUMN) / 2)


def _live(level: float) -> float:
    """The part of the microphone level that is voice: a quiet room leaves the page flat."""
    return min(1.0, max(0.0, (level - 0.30) / 0.52)) ** 1.25


def block(painter: QPainter, rect: QRectF, radius: float, face, side, depth: float, down: float, edge=None) -> QRectF:
    """A raised part: its side, and its face `depth` above it, pressed in as far as `down` (0..1). Returns the face."""
    whole = rect.adjusted(0, depth, 0, 0)
    top = QRectF(rect.x(), rect.y() + depth * down, rect.width(), rect.height() - depth)
    kit.rounded(painter, whole, radius, QColor(side))
    kit.rounded(painter, top, radius, QColor(face))
    if edge is not None:
        kit.rounded(painter, top.adjusted(0.5, 0.5, -0.5, -0.5), radius - 0.5, None, pen=edge)
    return top


def _dark() -> bool:
    return theme.active().name == "dark"


def _sides() -> tuple[str, str]:
    """The side and the edge of a raised part in the page's own colour."""
    return ("#05070A", "#343B49") if _dark() else ("#B9C3D3", "#D3DAE5")


def _lock(painter: QPainter, x: float, middle: float, colour) -> None:
    painter.setPen(QPen(QColor(colour), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(x + 2.5, middle - 7, 7, 8), 0, 180 * 16)
    kit.rounded(painter, QRectF(x, middle - 2.5, 12, 9), 2, QColor(colour))


@dataclass
class _Frame:
    """Where everything stands at the size the window has."""

    left: float
    right: float
    scale: float        # of the large words; 1 is the size they were drawn at
    head: float         # the baseline of the first large line
    words: float        # how wide the words may run
    middle: QPointF     # of the pipes
    lower: float        # where the last dictation and the figures begin
    foot: float         # the middle of the last line


class Home(Scene):
    """The words at the left, the pipes beside them, and what was said last underneath."""

    TURN = 0.30  # seconds in which the words of one state give way to those of the next

    def __init__(self, host):
        super().__init__(host)
        self.field = pipework.Field()
        self._pictures: pipework.PipePictures | None = None
        self._seams: tuple[object, QPixmap] | None = None
        self._voice: deque[float] = deque([0.0] * (3 * STEPS), maxlen=3 * STEPS)  # the newest first
        self._due = 0.0             # seconds of voice still to be sampled
        self._print: np.ndarray | None = None  # the imprint of the last dictation, one value for each pipe
        self._time = 0.0            # seconds in this state
        self._leaving: tuple[str, Facts] | None = None
        self._turn = 1.0
        self._seen = self.facts
        self._key = motion.Spring(0.0, stiffness=620, damping=24)
        self._hand = motion.Spring(0.0, stiffness=120, damping=20)
        self._pointer = QPointF(-999, -999)
        self._opened = False

    # ---- where things stand ----------------------------------------------------------------

    def _frame(self) -> _Frame:
        width, height = float(self.width()), float(self.height())
        left = _side(width)
        right = width - left
        scale = min(1.18, max(0.74, min(height / 662.0, (right - left) / 908.0)))
        lower = height - 46 - (148 if height < 600 else 166)
        middle = QPointF(left + (right - left) * 0.755, lower * 0.50 + 10)
        return _Frame(left, right, scale, lower * 0.30 + 6 * scale, (right - left) * 0.50, middle, lower, height - 27)

    def _lay(self) -> None:
        """Set the pipes out again: the window has another size or shows another page."""
        width, height = float(self.width()), float(self.height())
        frame = self._frame()
        if self.full:
            start, bottom = frame.left + frame.words - 18, frame.lower - 8

            def free(x, y):
                return pipework.smooth((x - start) / 150) * pipework.smooth((bottom - y) / 80)
            self.field.lay(QRectF(0, 0, width, frame.lower + 20), frame.middle, free)
        else:
            start = width * 0.52

            def free(x, y):
                return pipework.smooth((x - start) / 170) * 0.55
            self.field.lay(QRectF(0, 0, width, height + 30), QPointF(frame.middle.x(), height * 0.5 + 9), free)
        self._print = self._seams = None
        self.field.move(*self._goal(), 1.0)

    def place(self) -> None:
        frame = self._frame()
        x, y = frame.left, self._buttons_at(frame)
        for button in self.shown_buttons() if self.full else []:
            size = button.sizeHint()
            button.setGeometry(round(x), round(y), size.width(), size.height())
            x += size.width() + 12

    @staticmethod
    def _buttons_at(frame: _Frame) -> float:
        return min(frame.lower - 62, frame.head + 218 * frame.scale)

    def resizeEvent(self, event) -> None:
        self._lay()
        super().resizeEvent(event)

    # ---- what moves ------------------------------------------------------------------------

    def state_changed(self, before: str) -> None:
        self._leaving, self._turn, self._time = (before, self._seen), 0.0, 0.0
        if self.state in base.LIVE and before not in base.LIVE:
            self._voice.extendleft([0.0] * len(self._voice))
        elif before in base.LIVE:  # what was said stays in the page
            said = self._heard()
            self._print = said if len(said) and said.max() > 0.12 else None
        self._wake()

    def level_changed(self) -> None:
        if not motion.clock().enabled:  # nothing runs by itself: every pipe stands as high as the voice is loud
            self._voice.extendleft([_live(self.level)] * len(self._voice))
        self._wake()

    def facts_changed(self, before: Facts) -> None:
        if before.page != self.facts.page:
            self._lay()
        if before.pressed != self.facts.pressed:
            self._key.target = 1.0 if self.facts.pressed else 0.0
            self._wake()

    def _heard(self) -> np.ndarray:
        """How loud the voice was when the wave that is at each pipe now left the middle."""
        voice = np.fromiter(self._voice, np.float64, len(self._voice))
        return np.interp(self.field.far / SPEED * STEPS, np.arange(len(voice)), voice)

    def _ripple(self) -> np.ndarray:
        """The page before anything was said: the mark's own waves, standing still."""
        far = self.field.far
        return 0.75 * np.exp(-far / 190.0) * (0.5 + 0.5 * np.cos(far / 25.0)) ** 1.5

    def _goal(self) -> tuple[np.ndarray, np.ndarray]:
        """How high every pipe wants to be, in pixels, and how warm."""
        field, state, now = self.field, self.state, self._time
        far = field.far
        moving = motion.clock().enabled
        core = (far < pipework.PITCH_X * 1.05).astype(float)  # the seven pipes in the middle: where the voice goes in
        rest = self._print if self._print is not None and len(self._print) == len(far) else self._ripple()
        calm = TALL * 0.36 * rest * (1.0 - core)
        if state in base.LIVE:
            fall = np.exp(-((far / 330.0) ** 2))
            said = self._heard() * fall
            if not moving:
                said = said * (0.62 + 0.38 * np.cos(far / 26.0))
            height, warmth = TALL * said ** 1.35, 0.98 * said ** 1.15
            if state == "handsfree":  # a ring stands around the voice: the microphone stays open by itself
                ring = np.exp(-(((far - 190.0) / 15.0) ** 2))
                height, warmth = np.maximum(height, 17.0 * ring), np.maximum(warmth, 0.75 * ring)
            height, warmth = np.maximum(height * (1.0 - core), 20.0 * core), np.maximum(warmth, core)
        elif state == "working":  # a slope runs over the pipes towards the words
            head = field.x.max(initial=0.0) + 60 - (now * 520.0) % 820.0 if moving else field.middle.x()
            slope = np.exp(-(((field.x + field.y * 0.35 - head - field.middle.y() * 0.35) / 58.0) ** 2))
            height, warmth = calm * 0.7 + 34.0 * slope, 0.95 * slope
        elif state == "loading":
            swell = 0.5 + 0.5 * np.cos(far / 30.0 - now * 2.6)
            height = 24.0 * np.exp(-far / 170.0) * swell * (1.0 - core) + 14.0 * core
            warmth = np.maximum(0.30 * np.exp(-far / 120.0) * swell, 0.55 * core)
        elif state == "problem":
            height, warmth = calm * 0.25 + 20.0 * core, core
        else:
            height, warmth = calm + 20.0 * core, (0.20 * rest if self._print is not None else 0.0) + core
            if state == "done" and moving:  # one ring goes out: it is written
                ring = np.exp(-(((far - now * 520.0) / 34.0) ** 2)) * math.exp(-now * 1.6)
                height, warmth = height + 34.0 * ring, np.maximum(warmth, ring)
        if self._hand.value > 0.01:  # the page rises to meet the pointer
            near = np.exp(-(((field.x - self._pointer.x()) ** 2 + (field.y - self._pointer.y()) ** 2) / 58.0 ** 2))
            height = height + 13.0 * near * self._hand.value
        if self._key.value > 0.01:
            height = height - 9.0 * core * self._key.value
        return np.maximum(height, 0.0), warmth

    def _wake(self) -> None:
        motion.clock().add(self._step)

    def _step(self, seconds: float) -> bool:
        if not math.isfinite(seconds) or not self.isVisible():
            self._turn, self._leaving = 1.0, None
            self._key.snap()
            self._hand.snap()
            self.field.move(*self._goal(), 1.0)
            self.update()
            return False
        busy = self.state in base.LIVE or self.state in ("working", "loading")
        self._time += seconds
        if self.state in base.LIVE:
            self._due += seconds * STEPS
            for _ in range(int(self._due)):
                self._voice.appendleft(self._voice[0] + (_live(self.level) - self._voice[0]) * 0.35)
            self._due %= 1.0
        if self.state == "done" and self._time < 1.6:
            busy = True
        if self._turn < 1.0:
            self._turn = min(1.0, self._turn + seconds / self.TURN)
            if self._turn >= 1.0:
                self._leaving = None
            busy = True
            self.update()
        for spring in (self._key, self._hand):
            if spring.moving:
                busy = spring.step(seconds) or busy
                self.update()
        pace = 26.0 if self.state in base.LIVE else 9.0
        busy = self.field.move(*self._goal(), 1.0 - math.exp(-pace * seconds)) or busy
        start = 0 if not len(self.field.x) else max(0, int(self.field.x.min() - pipework.PITCH_X))
        self.update(start, 0, self.width() - start, math.ceil(self.field.area.height()))
        return busy

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._opened and motion.clock().enabled:  # the first time, the pipes rise out of a flat page
            self.field.height = np.zeros(len(self.field.x))
            self.field.warmth = np.zeros(len(self.field.x))
        self._opened = True
        self._wake()

    def mouseMoveEvent(self, event) -> None:
        self._pointer = event.position()
        self._hand.target = 1.0
        self._wake()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event) -> None:
        self._hand.target = 0.0
        self._wake()
        super().leaveEvent(event)

    # ---- painting --------------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p, ratio = theme.active(), self.devicePixelRatioF()
        painter.fillRect(event.rect(), QColor(p.window))
        if self._pictures is None or self._pictures.key != (p, ratio):
            self._pictures, self._seams = pipework.PipePictures(p, ratio), None
        if self._seams is None:
            self._seams = ((p, ratio), self.field.seams(p, ratio))
        painter.drawPixmap(self.field.area.topLeft(), self._seams[1])
        self.field.paint(painter, self._pictures, bad=self.state == "problem")
        frame = self._frame()
        draw = self._words if self.full else self._ribbon
        if self._turn < 1.0 and self._leaving is not None:
            out, come = min(1.0, self._turn / 0.45), motion.ease_out((self._turn - 0.3) / 0.7)
            painter.setOpacity(1.0 - out)
            draw(painter, frame, *self._leaving, -8.0 * out)
            painter.setOpacity(come)
            draw(painter, frame, self.state, self.facts, 10.0 * (1.0 - come))
            painter.setOpacity(1.0)
        else:
            draw(painter, frame, self.state, self.facts, 0.0)
            self._seen = self.facts
        if self.full:
            self._below(painter, frame)
        else:
            painter.fillRect(QRectF(0, self.height() - 1, self.width(), 1), QColor(p.border))
        painter.end()

    def _said(self, facts: Facts, state: str) -> str:
        """The app's own sentence, where it says more than the large words do."""
        if state == "idle":
            return ""
        if state in base.LIVE:
            return base.aside(state, facts)
        if state == "done" and facts.last_words and not facts.copied:
            return "1 word" if facts.last_words == 1 else f"{facts.last_words} words"
        said = base.aside(state, facts)
        return "" if said.rstrip("….") == HEADS.get(state) else said

    def _words(self, painter: QPainter, frame: _Frame, state: str, facts: Facts, shift: float) -> None:
        """The large words, the sentence under them, and the languages and the model in use."""
        p, s = theme.active(), frame.scale
        pixels = round(58 * s)
        x, y = frame.left, frame.head + shift
        if state == "idle":
            face = kit.font(T, pixels, 600, spacing=-0.026 * pixels)
            used = kit.text(painter, x - pixels * 0.05, y, facts.verb, face, p.text)
            self._keycap(painter, x + used + pixels * 0.30, y, pixels, frame.words - used - pixels * 0.30, facts.key)
            kit.text(painter, x - pixels * 0.03, y + pixels * 1.22, facts.tail, face, p.text)
            after = y + pixels * 1.22
            rows = facts.hint.split("\n")
        else:
            head = HEADS.get(state) or base.title(state, facts)
            while pixels > 26 and kit.advance(head, kit.font(T, pixels, 600, spacing=-0.026 * pixels)) > frame.words:
                pixels -= 2
            face = kit.font(T, pixels, 600, spacing=-0.026 * pixels)
            kit.text(painter, x - pixels * 0.05, y, head, face, p.danger if state == "problem" else p.text)
            after = y
            if state in base.LIVE:
                way = f"Press {facts.key} to finish." if facts.ends == "press" else "Let go to finish."
                second = kit.font(T, 26 * s, 500, spacing=-0.3)
                after = y + 44 * s
                kit.text(painter, x, after, kit.elide(way, second, frame.words), second, p.accent)
            rows = [self._said(facts, state)]
        face = kit.font(T, 16 if s > 0.85 else 15, 400)
        leading = 24.0
        y = after + 38 * s
        room = int(max(1, (self._buttons_at(frame) - 34 - y) // leading + 1))
        lines = [line for row in rows if row for line in kit.wrap(row, face, frame.words, room)]
        for line in lines[:room]:
            kit.text(painter, x, y, line, face, p.muted)
            y += leading
        languages, model = base.line(facts)
        line = f"{languages}, {model}" if model else languages
        small = kit.font(T, 14, 500)
        painter.setBrush(Qt.BrushStyle.NoBrush)  # an open pipe from above
        painter.setPen(QPen(QColor(p.danger if state == "problem" else p.accent), 2.4))
        painter.drawEllipse(QPointF(x + 5, y + 3), 3.8, 3.8)
        kit.text(painter, x + 18, y + 8, kit.elide(line, small, frame.words - 18), small, p.faint)

    def _keycap(self, painter: QPainter, x: float, baseline: float, pixels: int, room: float, words: str) -> None:
        """The dictation key in the middle of the sentence: the largest thing on the page. It goes down with the real one."""
        size = pixels * 0.72
        while size > 14 and kit.advance(words, kit.font(T, size, 600)) + pixels * 0.62 > room:
            size -= 1
        face = kit.font(T, size, 600, spacing=-0.015 * size)
        width = kit.advance(words, face) + pixels * 0.62
        depth = max(5.0, pixels * 0.13)
        top = baseline - pixels * 0.36 - pixels * 0.60 - depth * 0.6
        down = min(1.0, max(0.0, self._key.value))
        colour = kit.blend(ACTION, ACTION_PRESSED, 0.6 * down)
        rect = block(painter, QRectF(x, top, width, pixels * 1.2 + depth), pixels * 0.19, colour, ACTION_SIDE, depth,
                     0.85 * down, kit.tone("#FFFFFF", 0.22))
        kit.text(painter, rect.center().x(), rect.center().y() + size * 0.35, words, face, "#FFFFFF", "c")

    def _below(self, painter: QPainter, frame: _Frame) -> None:
        """The last dictation and the four figures, and the last line of the window."""
        p, facts = theme.active(), self.facts
        top = frame.lower
        painter.fillRect(QRectF(frame.left, top, frame.right - frame.left, 1), QColor(p.border))
        label = kit.font(T, 13, 600)
        start = frame.left + (frame.right - frame.left) * 0.56
        kit.text(painter, frame.left, top + 30, "Last dictation", label, p.faint)
        words, colour = facts.last, p.text
        if not words:
            words, colour = "Nothing dictated yet. What you say appears here.", p.muted
        room = start - frame.left - 44
        rows = int((frame.foot - 28 - (top + 58)) // 25) + 1
        face = kit.font(T, 17, 400)
        if len(kit.wrap(words, face, room)) > rows:
            face = kit.font(T, 15, 400)
        for index, row in enumerate(kit.wrap(words, face, room, max(1, rows))):
            kit.text(painter, frame.left, top + 58 + index * 25, row, face, colour)
        figures = facts.figures[:4]
        if figures:
            pitch = (frame.right - start) / 2
            for index, (value, name) in enumerate(figures):
                x, y = start + pitch * (index % 2), top + 46 + (index // 2) * 54
                kit.text(painter, x, y, value, kit.font(T, 28, 600, spacing=-0.5), p.text)
                kit.text(painter, x, y + 19, name, kit.font(T, 13, 400), p.muted)
        foot(painter, frame.left, frame.right, frame.foot, facts)

    def _ribbon(self, painter: QPainter, frame: _Frame, state: str, facts: Facts, shift: float) -> None:
        """Above the history and the guide: the state, and a strip of the pipes beside it."""
        p = theme.active()
        limit = self.width() * 0.52 - frame.left
        middle = self.height() / 2 + shift
        head = base.title(state, facts)
        said = base.aside(state, facts)
        if state in base.LIVE:
            way = f"Press {facts.key} to finish." if facts.ends == "press" else "Let go to finish."
            said = f"{way} {said}".strip()
        face, small = kit.font(T, 25, 600, spacing=-0.4), kit.font(T, 14, 400)
        rows = kit.wrap(said, small, limit, 2)
        middle -= 9 * (len(rows) > 1)
        kit.text(painter, frame.left, middle - 2, kit.elide(head, face, limit), face,
                 p.danger if state == "problem" else p.text)
        for index, row in enumerate(rows):
            kit.text(painter, frame.left, middle + 20 + 18 * index, row, small, p.muted)


def foot(painter: QPainter, left: float, right: float, middle: float, facts: Facts) -> None:
    """What leaves this computer, and that closing the window keeps the tray."""
    p = theme.active()
    colour = p.success if facts.local else p.warning
    _lock(painter, left, middle - 1, colour)
    x = left + 21
    x += kit.text(painter, x, middle + 4, facts.privacy_title, kit.font(T, 13, 600), colour) + 9
    face = kit.font(T, 13, 400)
    x += kit.text(painter, x, middle + 4, kit.elide(facts.privacy, face, right - x), face, p.muted)
    for words in CLOSING:
        if kit.advance(words, face) <= right - x - 32:
            kit.text(painter, right, middle + 4, words, face, p.faint, "r")
            break


class Pill(PillLook):
    """The floating pill: a small raised plate with a row of openings that the voice lights from the middle."""

    HEIGHT = 58  # with the room its shadow needs

    @staticmethod
    def _face() -> QFont:
        return kit.font(T, 15, 600)

    @staticmethod
    def _chip(facts: PillFacts) -> float:
        return kit.advance(facts.chip, kit.font(T, 12, 700)) + 16 if facts.chip else 0.0

    @staticmethod
    def _sign(facts: PillFacts) -> float:
        """The room for what stands before the words: the openings, or the mark."""
        return pipework.COMB_SIZE[0] if facts.meter else 22.0

    def width(self, facts: PillFacts) -> int:
        chip = self._chip(facts)
        return math.ceil(16 + 16 + self._sign(facts) + 14 + kit.advance(facts.text, self._face())
                         + (chip + 12 if chip else 0) + 20)

    def paint(self, painter: QPainter, rect: QRectF, facts: PillFacts) -> None:
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        p, dark = theme.active(), _dark()
        body = rect.adjusted(8, 4, -8, -10)
        for spread in range(7, 0, -1):  # it floats over other windows: a soft shadow under it
            kit.rounded(painter, body.adjusted(-spread, 2 - spread * 0.4, spread, 2 + spread), 12 + spread,
                        kit.tone("#000000" if dark else "#1B2A4A", 0.030 if dark else 0.018))
        ground = p.surface
        side, edge = _sides()
        face = block(painter, body, 12, ground, side, 3.0, 0.0, edge)
        middle = face.center().y()
        lit = QColor({"done": p.success, "problem": p.danger}.get(facts.state, p.accent))
        if facts.clipping and facts.mode == "level":
            lit = QColor(p.danger)
        x = face.x() + 16
        if facts.meter:
            if facts.state == "handsfree":  # a bar at the edge says that the microphone stays open
                kit.rounded(painter, QRectF(face.x() + 6, middle - 9, 3, 18), 1.5, lit)
            pipework.paint_comb(painter, QPointF(x + pipework.COMB_SIZE[0] / 2, middle), facts.mode, facts.level, facts.phase,
                            facts.tick, kit.blend(ground, p.text, 0.24), lit)
        elif facts.state == "problem":
            kit.rounded(painter, QRectF(x, middle - 11, 22, 22), 11, lit)
            ink = "#1A0A0D" if dark else "#FFFFFF"
            kit.rounded(painter, QRectF(x + 9.8, middle - 5.5, 2.4, 6.6), 1.0, QColor(ink))
            kit.rounded(painter, QRectF(x + 9.8, middle + 3.0, 2.4, 2.4), 1.0, QColor(ink))
        else:
            pipework.paint_pipes(painter, QRectF(x, middle - 11, 22, 22), lit, fill=True)
        x += self._sign(facts) + 14
        right = face.right() - 18
        chip = self._chip(facts)
        if chip:
            place = QRectF(face.right() - 12 - chip, middle - 10.5, chip, 21)
            kit.rounded(painter, place, 5, QColor(p.accent_soft))
            kit.text(painter, place.center().x(), middle + 4.3, facts.chip, kit.font(T, 12, 700), p.accent, "c")
            right = place.left() - 12
        kit.text(painter, x, middle + 5.3, kit.elide(facts.text, self._face(), right - x), self._face(), p.text)


class Nav(NavLook):
    """The names of the places on the page itself; a cyan bar stands under the one on show."""

    column, margin = COLUMN + 2 * 15, MARGIN - 15  # a name has 15 pixels of air at each side

    @property
    def lead(self) -> int:
        return math.ceil(15 + 32 + kit.advance("Whistle", _name_face())) + 14

    def paint_bar(self, painter: QPainter, nav, at: float, span: float) -> None:
        p, rect = theme.active(), QRectF(nav.rect())
        painter.fillRect(rect, QColor(p.window))
        painter.fillRect(QRectF(0, rect.bottom() - 1, rect.width(), 1), QColor(p.border))
        if nav.lead:
            paint_name(painter, nav.start + 15, rect.center().y())
        if nav.chosen() is not None:
            width = max(12.0, span - 30)
            bar = QPainterPath(QPointF(at - width / 2, rect.bottom()))
            bar.lineTo(QPointF(at - width / 2 + 2.2, rect.bottom() - 3.5))
            bar.lineTo(QPointF(at + width / 2 - 2.2, rect.bottom() - 3.5))
            bar.lineTo(QPointF(at + width / 2, rect.bottom()))
            painter.fillPath(bar, QColor("#22B5D8" if _dark() else "#0089AC"))

    def paint_note(self, painter: QPainter, note, hover: float, chosen: float, focus: bool) -> None:
        p, rect = theme.active(), QRectF(note.rect())
        chosen = min(1.0, max(0.0, chosen))
        face = kit.font(T, 15, 500 + 10 * round(10 * chosen))
        width = kit.advance(note.text(), face)
        x, baseline = rect.center().x() - width / 2, rect.height() * 0.5 + 5
        colour = QColor(p.border_strong) if not note.isEnabled() else kit.blend(p.muted, p.text, max(hover, chosen))
        if hover * (1 - chosen) > 0.01:
            kit.rounded(painter, QRectF(x - 10, baseline - 21, width + 20, 32), 7, kit.tone(p.raised, hover * (1 - chosen)))
        kit.text(painter, x, baseline, note.text(), face, colour)
        if focus:
            kit.focus_ring(painter, QRectF(x - 10, baseline - 21, width + 20, 32), 7, p.accent)


def paint_name(painter: QPainter, x: float, middle: float) -> None:
    """The mark without its tile, and the name beside it."""
    p = theme.active()
    pipework.paint_pipes(painter, QRectF(x, middle - 11.5, 23, 23), "#22B5D8" if _dark() else "#0089AC", fill=True)
    kit.text(painter, x + 32, middle + 6.6, "Whistle", _name_face(), p.text)


def _name_face() -> QFont:
    return kit.font(T, 19, 700, spacing=-0.3)


class Pipes(Design):
    id = "pipes"
    label = "Pipes"
    blurb = "Your voice raises a field of open pipes, and they shine where it sounds."
    appearances = True
    nav = Nav()
    pill = Pill()
    families = (T, kit.UI, "Segoe UI")
    FOOT = 46
    DEPTH = 3.0  # how far a button stands above the page

    def palette(self, appearance: str = "system") -> theme.Palette:
        return LIGHT if theme.palette_for(appearance) is theme.LIGHT else DARK

    def font(self) -> QFont:
        """Without a weight of its own on the font's axis, so that the sheet's weights are kept."""
        kit.load_figtree()
        font = QFont(list(self.families))
        font.setPixelSize(14)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        return font

    def stylesheet(self, palette: theme.Palette) -> str:
        """The common sheet in the design's own typeface, with its tighter corners."""
        kit.load_figtree()
        face = f"'{T}', 'Segoe UI Variable Text', 'Segoe UI', sans-serif"
        return theme.stylesheet(palette) + f"""
QWidget {{ font-family: {face}; }}
QLabel#title {{ font-family: {face}; font-size: 34px; font-weight: 600; }}
QLabel#hero {{ font-family: {face}; font-size: 30px; font-weight: 600; }}
QLabel#display {{ font-family: {face}; font-size: 25px; font-weight: 600; }}
QLabel#statValue {{ font-family: {face}; font-size: 30px; font-weight: 600; }}
QLabel#keycap {{ font-family: {face}; }}
QLabel#badge {{ border-radius: 5px; }}
QFrame#offer {{ border-radius: 8px; }}
QPushButton {{ border-radius: 8px; }}
QPlainTextEdit, QLineEdit, QComboBox, QSpinBox {{ border-radius: 7px; }}
QListWidget {{ border-radius: 8px; }}
QListWidget::item {{ border-radius: 6px; }}
QMenu {{ border-radius: 8px; }}
QMenu::item {{ border-radius: 5px; }}
"""

    def paint_foot(self, painter: QPainter, rect: QRectF, facts: Facts) -> None:
        side = _side(rect.width())
        foot(painter, rect.left() + side, rect.right() - side, rect.center().y(), facts)

    def scene(self, host) -> Scene:
        return Home(host)

    def mark(self, painter: QPainter, rect: QRectF, recording: bool = False) -> None:
        pipework.paint_mark(painter, rect, recording)

    # ---- buttons and keys --------------------------------------------------------------------

    def button_size(self, button, words: float, line: float) -> QSize:
        return QSize(round(words + (24 if button.objectName() == "ghost" else 38)), max(43, round(line + 20)))

    def paint_button(self, painter: QPainter, button, hover: float, press: float, light: float) -> bool:
        p, dark, look = theme.active(), _dark(), button.objectName()
        rect = QRectF(button.rect()).adjusted(1, 1, -1, -1)
        checked = button.isCheckable() and button.isChecked()
        primary = look == "primary" or checked
        face = QFont(button.font())
        if primary:
            face.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetricsF(face)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        press = min(1.0, max(0.0, press))
        if look == "ghost":
            kit.rounded(painter, rect.adjusted(0, 3, 0, -3), 7, kit.tone(p.raised, hover))
            top, ink = rect, kit.blend(p.muted, p.text, hover) if button.isEnabled() else QColor(p.border_strong)
        elif not button.isEnabled():
            top = rect.adjusted(0, self.DEPTH, 0, 0)
            kit.rounded(painter, top.adjusted(0.5, 0.5, -0.5, -0.5), 8, None, pen=p.border)
            ink = QColor(p.faint)
        else:
            if button.property("stop"):  # the way out of a recording
                colour, side, edge, ink = QColor(RECORDING if dark else "#D42A44"), "#7E1426", \
                    kit.tone("#FFFFFF", 0.2), QColor("#FFFFFF")
                colour = kit.blend(colour, "#B01C34", 0.8 if not dark else 1.0)
            elif primary:
                colour, side, edge, ink = kit.blend(ACTION, "#006683" if not dark else "#007F9F", hover), \
                    ACTION_SIDE, kit.tone("#FFFFFF", 0.18), QColor("#FFFFFF")
            else:
                side, edge = _sides()
                colour, edge = kit.blend(p.surface, p.raised, 0.9 * press), kit.blend(edge, p.accent, 0.7 * hover)
                ink = QColor(p.text)
            resting = 0.30 * (1.0 - hover)  # under the pointer it comes up to meet the finger
            top = block(painter, rect, 8, colour, side, self.DEPTH + 1, max(resting, press), edge)
        kit.text(painter, top.center().x(), top.center().y() + (metrics.ascent() - metrics.descent()) / 2,
                 button.text(), face, ink, "c")
        if button.keyboard_focus:
            kit.focus_ring(painter, top.adjusted(2.5, 2.5, -2.5, -2.5), 5.5, "#FFFFFF" if primary and look != "ghost"
                           else p.accent)
        return True

    def paint_keycap(self, painter: QPainter, key, down: float, hover: float) -> bool:
        p = theme.active()
        rect = QRectF(key.rect()).adjusted(1, 1, -1, -1)
        down = min(1.0, max(0.0, down))
        side, edge = _sides()
        top = block(painter, rect, 8, kit.blend(kit.blend(p.surface, p.raised, 0.5 * hover), ACTION, down),
                    kit.blend(side, ACTION_SIDE, down), 5.0, 0.8 * down, kit.blend(edge, ACTION, max(down, 0.6 * hover)))
        pixels = 17.0 * key.scale
        while pixels > 9 and kit.advance(key.text(), kit.font(T, pixels, 600)) > top.width() - 14:
            pixels -= 1
        kit.text(painter, top.center().x(), top.center().y() + pixels * 0.35, key.text(), kit.font(T, pixels, 600),
                 kit.blend(p.text, "#FFFFFF", down), "c")
        return True

    def paint_meter(self, painter: QPainter, rect: QRectF, mode: str, level: float, clipping: bool, phase: float,
                    tick: float) -> bool:
        p = theme.active()
        lit = p.danger if clipping and mode == "level" else p.success if mode == "check" else p.accent
        pipework.paint_comb(painter, rect.center(), mode, level, phase, tick, kit.blend(p.window, p.text, 0.22), QColor(lit))
        return True


DESIGN = Pipes()
