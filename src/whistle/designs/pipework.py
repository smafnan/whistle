"""The pipework: a field of round open pipes that stand in the page and rise out of it, and the mark made of five.

A whistle is an open pipe. A pipe at rest is flush with the page and nothing of it is drawn but a
fine ring, so words can stand on the same surface. What raises a pipe is worked out for the whole
field at once (numpy); what is drawn is a small picture of a pipe for each height and glow, made
once and then only copied. That keeps a frame cheap although every pipe has a lit rim, a round
body and a bore that shines when sound goes through it.
"""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient

from . import kit

PITCH_X = 29.4
PITCH_Y = PITCH_X * math.sqrt(3) / 2   # round pipes packed as close as they go
RADIUS = 13.9
BORE = 0.63                # the opening, as a share of the pipe
GLOWS = 12                 # steps between a silent pipe and a sounding one
SHOWN = 0.7                # a pipe lower than this is flush with the page


def smooth(value):
    value = np.clip(value, 0.0, 1.0)
    return value * value * (3 - 2 * value)


class Tints:
    """The colours of a pipe on the page of one palette."""

    def __init__(self, palette):
        self.page = palette.window
        if palette.name == "light":
            self.low, self.high = "#EEF2F6", "#FFFFFF"
            self.shade, self.body, self.shine = "#A9B6C6", "#D5DDE7", "#FAFCFE"
            self.deep, self.depth = "#8A99AC", "#C3CEDA"
            self.hot, self.hot_shade, self.hot_shine = "#0A93B4", "#00566E", "#7FDDF0"
            self.core, self.halo = "#E6FCFF", "#19BADC"
            self.rim, self.seam = QColor(105, 122, 146, 90), QColor(70, 92, 122, 34)
            self.bad, self.bad_shade, self.bad_shine, self.bad_core = "#D8304A", "#821528", "#F58C9B", "#FFE9EC"
        else:
            self.low, self.high = "#171B22", "#39414E"
            self.shade, self.body, self.shine = "#050609", "#1B2028", "#4B5564"
            self.deep, self.depth = "#030406", "#0E1116"
            self.hot, self.hot_shade, self.hot_shine = "#0C89A8", "#003747", "#58D3EC"
            self.core, self.halo = "#DDFBFF", "#25C5E8"
            self.rim, self.seam = QColor(0, 0, 0, 130), QColor(150, 180, 210, 24)
            self.bad, self.bad_shade, self.bad_shine, self.bad_core = "#C42F45", "#4F0F1B", "#F2798A", "#FFE3E7"


def _circle(middle: QPointF, radius: float) -> QPainterPath:
    path = QPainterPath()
    path.addEllipse(middle, radius, radius)
    return path


class PipePictures:
    """Pictures of a pipe by height, glow and whether something is wrong, made when first asked for."""

    def __init__(self, palette, ratio: float):
        self.tints, self.ratio, self.key = Tints(palette), ratio, (palette, ratio)
        self._made: dict[tuple[int, int, bool], QPixmap] = {}
        self.side = 2 * RADIUS + 4               # how wide a picture is, and
        self.above = RADIUS + 2                  # how far its top edge lies above the middle of the pipe's mouth

    def get(self, height: int, glow: int, bad: bool) -> QPixmap:
        """`height` is in pixels of the screen."""
        key = (height, glow, bad)
        picture = self._made.get(key)
        if picture is None:
            picture = self._made[key] = self._draw(height / self.ratio, glow / (GLOWS - 1), bad)
        return picture

    def _draw(self, height: float, warm: float, bad: bool) -> QPixmap:
        t, ratio = self.tints, self.ratio
        picture = QPixmap(math.ceil(self.side * ratio), math.ceil((2 * RADIUS + height + 4) * ratio))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot, shade, shine, core = ((t.bad, t.bad_shade, t.bad_shine, t.bad_core) if bad
                                   else (t.hot, t.hot_shade, t.hot_shine, t.core))
        middle = QPointF(self.side / 2, self.above)
        left, right, foot = middle.x() - RADIUS, middle.x() + RADIUS, middle.y() + height

        body = QPainterPath(QPointF(left, middle.y()))
        body.lineTo(left, foot)
        body.arcTo(QRectF(left, foot - RADIUS, 2 * RADIUS, 2 * RADIUS), 180, 180)
        body.lineTo(right, middle.y())
        body.closeSubpath()
        round_ = QLinearGradient(left, 0, right, 0)  # light falls on it from the left
        for at, cold, heated in ((0.0, t.shade, shade), (0.26, t.shine, shine), (0.55, t.body, hot), (1.0, t.shade, shade)):
            round_.setColorAt(at, kit.blend(cold, heated, 0.85 * warm))
        painter.fillPath(body, round_)
        lost = QLinearGradient(0, middle.y(), 0, foot + RADIUS)
        lost.setColorAt(0.0, kit.tone(t.page, 0.0))
        lost.setColorAt(1.0, kit.tone(t.page, 0.78))  # the foot of a pipe is lost in the page
        painter.fillPath(body, lost)

        lift = min(1.0, height / 34.0)
        rim = kit.blend(kit.blend(t.low, t.high, 0.25 + 0.75 * lift), shine, 0.55 * warm)
        lit = QLinearGradient(QPointF(left, middle.y() - RADIUS), QPointF(right, middle.y() + RADIUS))
        lit.setColorAt(0.0, kit.blend(rim, "#FFFFFF", 0.25))
        lit.setColorAt(1.0, kit.blend(rim, t.shade, 0.22))
        painter.fillPath(_circle(middle, RADIUS - 0.4), lit)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(kit.tone(t.rim, t.rim.alphaF() * min(1.0, height / 5.0)), 0.8))
        painter.drawEllipse(middle, RADIUS - 0.5, RADIUS - 0.5)

        bore = RADIUS * BORE
        dark = QLinearGradient(0, middle.y() - bore, 0, middle.y() + bore)  # the near wall of the bore catches light
        dark.setColorAt(0.0, QColor(t.deep))
        dark.setColorAt(1.0, QColor(t.depth))
        painter.fillPath(_circle(middle, bore), dark)
        if warm > 0.01:  # sound goes through it: it shines from inside
            light = QRadialGradient(middle, bore)
            light.setColorAt(0.0, kit.tone(core, warm))
            light.setColorAt(0.45, kit.tone(kit.blend(core, t.halo if not bad else hot, 0.55), warm))
            light.setColorAt(1.0, kit.tone(hot, 0.95 * warm))
            painter.fillPath(_circle(middle, bore), light)
        shown = min(1.0, height / 7.0) ** 0.7  # a pipe comes out of the page, it does not appear on it
        if shown < 1.0:  # the finished pipe as a whole, so that its parts do not show through each other
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            painter.fillRect(QRectF(0, 0, self.side + 1, 2 * RADIUS + height + 5), QColor(0, 0, 0, round(255 * shown)))
        painter.end()
        return picture


class Field:
    """Where the pipes stand, how high each one is and how much it glows."""

    def __init__(self):
        self.x = self.y = self.far = self.free = np.zeros(0, np.float32)
        self.height = self.warmth = np.zeros(0, np.float32)
        self.area = QRectF()
        self.middle = QPointF()

    def lay(self, area: QRectF, middle: QPointF, free) -> None:
        """Fill `area` with pipes, one of them exactly in the `middle`. `free(x, y)` says, from 0 to 1,
        how far a pipe may rise where it stands: 0 under words."""
        rows = range(math.floor((area.top() - middle.y()) / PITCH_Y) - 1,
                     math.ceil((area.bottom() - middle.y()) / PITCH_Y) + 2)
        columns = np.arange(math.floor((area.left() - middle.x()) / PITCH_X) - 1,
                            math.ceil((area.right() - middle.x()) / PITCH_X) + 2)
        x = np.concatenate([middle.x() + (columns + (0.5 if row % 2 else 0.0)) * PITCH_X for row in rows])
        y = np.concatenate([np.full(len(columns), middle.y() + row * PITCH_Y) for row in rows])
        may = free(x, y)
        keep = may > 0.004
        self.x, self.y, self.free = x[keep], y[keep], may[keep]
        self.far = np.hypot(self.x - middle.x(), self.y - middle.y())
        self.area, self.middle = QRectF(area), QPointF(middle)
        self.height, self.warmth = np.zeros(len(self.x)), np.zeros(len(self.x))

    def move(self, height, warmth, share: float) -> bool:
        """Bring every pipe a `share` of its way to `height` and `warmth`. True while any still moves."""
        height, warmth = height * self.free, np.clip(warmth, 0.0, 1.0) * np.minimum(1.0, self.free * 1.6)
        self.height += (height - self.height) * share
        self.warmth += (warmth - self.warmth) * share
        if len(self.x) and (np.abs(height - self.height).max() > 0.12 or np.abs(warmth - self.warmth).max() > 0.02):
            return True
        self.height, self.warmth = height, warmth
        return False

    def paint(self, painter: QPainter, pictures: PipePictures, bad: bool = False) -> None:
        """Back to front, so that a pipe covers the feet of those behind it."""
        ratio = pictures.ratio
        up = np.nonzero(self.height > SHOWN)[0]
        if not len(up):
            return
        tall = np.rint(self.height[up] * ratio).astype(int)
        warm = np.rint(self.warmth[up] * (GLOWS - 1)).astype(int)
        left = np.rint((self.x[up] - pictures.side / 2) * ratio) / ratio
        top = np.rint((self.y[up] - self.height[up] - pictures.above) * ratio) / ratio
        for x, y, height, glow in zip(left.tolist(), top.tolist(), tall.tolist(), warm.tolist(), strict=True):
            painter.drawPixmap(QPointF(x, y), pictures.get(height, glow, bad))

    def seams(self, palette, ratio: float) -> QPixmap:
        """The fine rings of the pipes at rest, strongest around the middle: a picture as large as the area."""
        picture = QPixmap(max(1, math.ceil(self.area.width() * ratio)), max(1, math.ceil(self.area.height() * ratio)))
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.GlobalColor.transparent)
        painter = QPainter(picture)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.translate(-self.area.topLeft())
        seam = Tints(palette).seam
        for x, y, may in zip(self.x.tolist(), self.y.tolist(), self.free.tolist(), strict=True):
            painter.setPen(QPen(kit.tone(seam, seam.alphaF() * may), 1.0))
            painter.drawEllipse(QPointF(x, y), RADIUS, RADIUS)
            painter.drawEllipse(QPointF(x, y), RADIUS * BORE, RADIUS * BORE)
        painter.end()
        return picture


# ---- the same idea in small: the row of openings in the pill and in dialogs ------------------------

CELL = 7.2  # from one opening to the next


def cells(columns: int = 9, rows: int = 3) -> list[tuple[float, float]]:
    """The middles of `rows` rows of openings around (0, 0); the middle row is the longest."""
    result = []
    for row in range(rows):
        count = columns - abs(row - rows // 2)
        result += [((index - (count - 1) / 2) * CELL, (row - rows // 2) * CELL * math.sqrt(3) / 2)
                   for index in range(count)]
    return result


COMB = cells()
COMB_SIZE = (9 * CELL, 2 * CELL * math.sqrt(3) / 2 + CELL)
_TICK = ((-1.6, 0.0), (-0.55, 1.0), (2.0, -1.1))  # where the strokes of a tick run


def paint_comb(painter: QPainter, middle: QPointF, mode: str, level: float, phase: float, tick: float,
               rest: QColor, lit: QColor) -> None:
    """The openings in one of their modes: "level" follows the voice, "dots" runs, "check" draws a tick.

    A silent opening is a small ring; sound fills it."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    half = COMB_SIZE[0] / 2
    fade = tick if mode == "check" else 0.0
    for x, y in COMB:
        far = math.hypot(x, y) / half
        if mode == "level":
            swell = 0.82 + 0.18 * math.sin(phase * 13.0 - far * 7.0)  # the wave runs outwards
            heat = min(1.0, max(0.0, (level * 1.5 * swell - far) / 0.30 + 0.35)) if level > 0.03 else 0.0
        elif mode == "dots":
            head = (phase * 1.5) % 2.9 - 1.45 if phase else 0.0
            heat = math.exp(-((x / half - head) / 0.30) ** 2)
        else:
            heat = 0.0
        ink = kit.blend(rest, lit, heat)
        ink.setAlphaF(ink.alphaF() * (1.0 - 0.8 * fade))
        wide = 1.3 + 1.7 * heat  # the ring closes to a full disc
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(ink, wide))
        radius = 2.4 + 0.55 * heat - wide / 2 + 0.65
        painter.drawEllipse(QPointF(middle.x() + x, middle.y() + y), radius, radius)
    if fade > 0.01:
        start, corner, end = (QPointF(middle.x() + x * 5.2, middle.y() + y * 5.4) for x, y in _TICK)
        path = QPainterPath(start)
        path.lineTo(start + (corner - start) * min(1.0, fade / 0.36))
        if fade > 0.36:
            path.lineTo(corner + (end - corner) * ((fade - 0.36) / 0.64))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(lit, 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)
    painter.restore()


# ---- the mark: five pipes of one length, hung so that they write a W -------------------------------

# In a square of 64 units: width of a pipe, gap, length, and where the mouths of the five lie.
LARGE = (7.6, 2.6, 26.0, (13.0, 25.0, 17.0, 25.0, 13.0))
SMALL = (8.0, 4.0, 24.0, (12.0, 28.0, 16.0, 28.0, 12.0))  # at 16 and 32 pixels every edge falls between two pixels


def paint_pipes(painter: QPainter, rect: QRectF, colour, glow=None, pixels: float | None = None,
                fill: bool = False) -> None:
    """The five pipes in the square `rect`; their mouths shine in `glow` where there is room for it.

    `fill` makes them as large as the square allows, for the mark without its tile."""
    side = min(rect.width(), rect.height())
    pixels = side if pixels is None else pixels
    wide, gap, long_, mouths = SMALL if pixels < 40 and not fill else LARGE
    whole = 5 * wide + 4 * gap
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.translate(rect.x(), rect.y())
    painter.scale(side / 64, side / 64)
    if fill:
        painter.translate(32, 32)
        painter.scale(64 / whole, 64 / whole)
        painter.translate(-32, -32)
    painter.setPen(Qt.PenStyle.NoPen)
    for index, top in enumerate(mouths):
        x = 32 - whole / 2 + index * (wide + gap)
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(QRectF(x, top, wide, long_), wide / 2, wide / 2)
        if glow is not None and pixels >= 40:
            painter.setBrush(QColor(glow))
            painter.drawEllipse(QPointF(x + wide / 2, top + wide / 2), wide * 0.29, wide * 0.29)
    painter.restore()


def paint_mark(painter: QPainter, rect: QRectF, recording: bool = False, pixels: float | None = None) -> None:
    """The mark on its tile: graphite, and red while the microphone is on."""
    side = min(rect.width(), rect.height())
    ground = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    ground.setColorAt(0.0, QColor("#F0384B" if recording else "#2B323D"))
    ground.setColorAt(1.0, QColor("#B9142E" if recording else "#0C0F14"))
    kit.rounded(painter, rect, side * 0.235, ground)
    if (pixels or side) >= 40 and not recording:  # a light edge, so that the tile stands on a dark taskbar too
        line = side / 64
        kit.rounded(painter, rect.adjusted(line / 2, line / 2, -line / 2, -line / 2), side * 0.228,
                    pen="#465163", pen_width=line)
    paint_pipes(painter, rect, "#FFFFFF" if recording else "#E9F9FD", "#B9142E" if recording else "#00A6CB", pixels)
