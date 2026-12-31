"""Write the two pictures of the Setup program (installer/Whistle.iss) from the drawing the app uses itself.

The tall picture stands on the last page of Setup: the mark, the name and the field of the
Pipes design. The small one stands at the top right of every other
page: the icon of the design a new copy starts in. Each is written at three sizes, for
screens set to 100 %, 150 % and 200 %.

scripts/BuildInstaller.ps1 runs this with the folder to write to. By hand, from the project
folder in PowerShell:
    $env:PYTHONPATH = "src"; .venv\\Scripts\\python.exe scripts\\make_installer_art.py .cache\\installer\\art
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter

from whistle import designs
from whistle.designs import kit, pipes, pipework

TALL = (164, 314)  # what Inno Setup shows at 100 %
SMALL = 55
SCALES = (1.0, 1.5, 2.0)


def tall(scale: float) -> QImage:
    """The mark and the name on graphite, and under them the pipes with a sound going through the middle."""
    width, height = TALL
    image = QImage(round(width * scale), round(height * scale), QImage.Format.Format_RGB888)
    painter = QPainter(image)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    painter.scale(scale, scale)
    painter.fillRect(0, 0, width, height, QColor(pipes.DARK.window))
    field = pipework.Field()
    field.lay(QRectF(-20, 150, width + 40, height - 130), QPointF(width / 2, 262),
              lambda x, y: pipework.smooth((y - 165) / 60))
    wave = np.exp(-field.far / 60) * (0.5 + 0.5 * np.cos(field.far / 14.0))
    field.move(8 + 40 * wave, wave ** 0.8, 1.0)
    painter.drawPixmap(field.area.topLeft(), field.seams(pipes.DARK, scale))
    field.paint(painter, pipework.PipePictures(pipes.DARK, scale))
    pipework.paint_pipes(painter, QRectF(width / 2 - 26, 38, 52, 52), "#E9F9FD", "#00A6CB", pixels=64, fill=True)
    kit.text(painter, width / 2, 126, "Whistle", kit.font(kit.FIGTREE, 27, 700, spacing=-0.4), pipes.DARK.text, "c")
    painter.end()
    return image


def small(scale: float) -> QImage:
    size = round(SMALL * scale)
    image = QImage(size, size, QImage.Format.Format_RGB888)
    image.fill(QColor("#FFFFFF"))  # the ground of Setup's page heads
    painter = QPainter(image)
    painter.drawPixmap(0, 0, designs.get(designs.DEFAULT).pixmap(size))
    painter.end()
    return image


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Give the folder to write the pictures to.")
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    application = QGuiApplication([])  # painting needs one; kept until the pictures are written
    for scale in SCALES:
        percent = round(scale * 100)
        for name, image in ((f"wizard-{percent}.bmp", tall(scale)), (f"wizard-small-{percent}.bmp", small(scale))):
            if not image.save(str(folder / name), "BMP"):
                raise SystemExit(f"Could not write {folder / name}")
            print(folder / name)
    del application


if __name__ == "__main__":
    main()
