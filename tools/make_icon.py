"""Genera l'icona dell'applicazione (PNG multi-risoluzione + ICO per Windows).

Uso::

    python tools/make_icon.py

Produce ``assets/icon.png`` (512×512) e ``assets/icon.ico`` (16…256 px).
L'icona è disegnata con Qt: un fumetto su carta, con la lettera "F".
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)

ASSETS = ROOT / "assets"


def draw_icon(size: int = 512) -> QImage:
    """Disegna l'icona alla dimensione richiesta."""
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    s = size / 512.0
    p.scale(s, s)

    # sfondo arrotondato con gradiente
    bg = QPainterPath()
    bg.addRoundedRect(QRectF(8, 8, 496, 496), 96, 96)
    grad = QLinearGradient(0, 0, 512, 512)
    grad.setColorAt(0.0, QColor("#ffd400"))
    grad.setColorAt(1.0, QColor("#ff8a00"))
    p.fillPath(bg, grad)
    p.setPen(QPen(QColor("#1a1a1a"), 18))
    p.drawPath(bg)

    # fumetto bianco con coda
    bubble = QPainterPath()
    bubble.addRoundedRect(QRectF(88, 96, 336, 216), 60, 60)
    tail = QPainterPath()
    tail.moveTo(180, 300)
    tail.lineTo(150, 396)
    tail.lineTo(268, 306)
    tail.closeSubpath()
    balloon = bubble.united(tail)
    p.setPen(QPen(QColor("#111111"), 16, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(QColor("#ffffff"))
    p.drawPath(balloon)

    # lettera F in stile fumetto
    font = QFont()
    font.setFamilies(["Bangers", "Impact", "DejaVu Sans"])
    font.setPixelSize(190)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QPen(QColor("#111111"), 8))
    p.drawText(QRectF(88, 96, 336, 216), Qt.AlignCenter, "F")

    # tre righe di "vignette" in basso (idea di tavola)
    p.setPen(QPen(QColor("#111111"), 12, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(120, 404, 120, 76), 14, 14)
    p.drawRoundedRect(QRectF(268, 404, 120, 76), 14, 14)
    p.end()
    return img


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)  # noqa: F841 - serve per i font
    ASSETS.mkdir(exist_ok=True)
    big = draw_icon(512)
    png = ASSETS / "icon.png"
    big.save(str(png), "PNG")

    # ICO multi-risoluzione (Qt non scrive ICO: si usa Pillow)
    try:
        from PIL import Image

        ico = ASSETS / "icon.ico"
        Image.open(png).save(ico, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
        print(f"scritti {png.name} e {ico.name}")
    except ImportError:  # pragma: no cover
        print(f"scritto {png.name} (Pillow assente: ICO non generato)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
