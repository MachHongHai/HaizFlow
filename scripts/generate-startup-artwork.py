"""Render the native startup bitmap with the HaizFlow timeline illustration.

Rendering happens at build time. The native startup window reads a BMP without
importing Qt, Pillow or model dependencies; localized text stays native/live.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
BRANDING = ROOT / "src/haizflow/desktop/assets/branding"
sys.path.insert(0, str(ROOT / "src"))
from haizflow import startup_splash as layout


def render(*, preview: Path | None = None, language: str = "vi") -> None:
    application = QGuiApplication.instance() or QGuiApplication([])
    # The offscreen Qt platform does not automatically enumerate Windows fonts.
    # Use installed fonts only for preview; never copy Microsoft fonts into assets.
    for name in ("SegUIVar.ttf", "segoeui.ttf", "seguisb.ttf"):
        installed_font = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name
        if installed_font.is_file():
            QFontDatabase.addApplicationFont(str(installed_font))
    image = QImage(*(size * 2 for size in layout.SIZE), QImage.Format.Format_RGB32)
    image.fill(QColor(layout.BACKGROUND_COLOR))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    renderer = QSvgRenderer(str(BRANDING / "startup-background.svg"))
    if not renderer.isValid():
        raise ValueError("Startup background SVG is invalid.")
    renderer.render(painter)
    painter.scale(2, 2)
    left, top, size = layout.MARK
    logo_rectangle = QRectF(left, top, size, size)
    clip = QPainterPath()
    clip.addRoundedRect(logo_rectangle, 10, 10)
    painter.save()
    painter.setClipPath(clip)
    logo = QImage(str(BRANDING / "haizflow-mark.png"))
    # The supplied mark has an opaque margin outside its rounded tile. Crop
    # the source tile and clip its corners while composing, not by editing it.
    painter.drawImage(logo_rectangle, logo, QRectF(96, 92, 1062, 1068))
    painter.restore()
    painter.setPen(QPen(QColor("#795646"), 1))
    painter.drawPath(clip)
    painter.end()
    if not image.save(str(BRANDING / "startup-splash.bmp"), "BMP"):
        raise ValueError("Could not save the native startup background.")
    if preview is not None:
        painter = QPainter(image)
        painter.scale(2, 2)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        font = QFont("Segoe UI Variable" if "Segoe UI Variable" in QFontDatabase.families() else "Segoe UI")
        font.setPixelSize(layout.WORDMARK_SIZE)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        widths = [painter.fontMetrics().horizontalAdvance(part) for part in ("Haiz", "Flow")]
        x, y, _, bottom = layout.WORDMARK
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        for part, width, color in zip(("Haiz", "Flow"), widths, layout.WORDMARK_COLORS):
            painter.setPen(QColor(color))
            painter.drawText(QRectF(x, y, width + 6, bottom - y), align, part)
            x += width
        font.setPixelSize(layout.STATUS_SIZE)
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(layout.STATUS_COLOR))
        x, y, right, bottom = layout.STATUS
        painter.drawText(QRectF(x, y, right - x, bottom - y), align, layout.StartupSplash(language=language).status)
        x, y, right, bottom = layout.ACTIVITY
        bar_height = bottom - y
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(layout.TRACK_COLOR))
        painter.drawRoundedRect(QRectF(x, y, right - x, bar_height), bar_height / 2, bar_height / 2)
        painter.setBrush(QColor(layout.ACTIVITY_COLOR))
        painter.drawRect(QRectF(x + 52, y, 68, bar_height))
        painter.end()
        preview.parent.mkdir(parents=True, exist_ok=True)
        image.save(str(preview))
    # Keep the QGuiApplication wrapper alive until painting is complete.
    del application


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path)
    parser.add_argument("--language", choices=("vi", "en"), default="vi")
    args = parser.parse_args()
    render(preview=args.preview, language=args.language)
