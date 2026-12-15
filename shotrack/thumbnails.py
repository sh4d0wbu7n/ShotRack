from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QStyledItemDelegate

from .utils import project_path

THUMB = Qt.UserRole + 1


class ThumbnailDelegate(QStyledItemDelegate):
    """Only resolve paths and decode images for visible cells."""

    def __init__(self, view, window, size):
        super().__init__(view)
        self.window = window
        self.size = QSize(*size)

    def sizeHint(self, option, index):
        return self.size

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        data = index.data(THUMB)
        if not data or not data[0] or not self.window.project_root:
            return
        try:
            path = project_path(self.window.project_root, data[0])
            icon = cached_icon(path, path.stat().st_mtime_ns, *data[1:])
        except (ValueError, OSError):
            return
        option.icon = icon
        option.features |= option.ViewItemFeature.HasDecoration
        option.decorationSize = self.parent().iconSize()


@lru_cache(maxsize=256)
def cached_icon(path, mtime_ns, approved, comment, media_type):
    return make_take_icon(path, approved, comment, media_type)


def make_take_icon(thumb: Path, approved: bool, has_comment: bool, media_type: str) -> QIcon:
    pixmap = QPixmap(str(thumb)).scaled(180, 104, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    canvas = QPixmap(180, 104)
    canvas.fill(QColor("#20242b"))

    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    x = (canvas.width() - pixmap.width()) // 2
    y = (canvas.height() - pixmap.height()) // 2
    painter.drawPixmap(x, y, pixmap)
    badge_text, badge_color = asset_badge(media_type)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(QColor(badge_color)))
    painter.drawRoundedRect(8, 8, 54, 20, 5, 5)
    painter.setPen(QColor("#ffffff"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(8)
    painter.setFont(font)
    painter.drawText(8, 8, 54, 20, Qt.AlignCenter, badge_text)
    if approved:
        pen = QPen(QColor("#27ae60"))
        pen.setWidth(5)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(2, 2, canvas.width() - 5, canvas.height() - 5)
    if has_comment:
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor("#ffd166")))
        painter.drawEllipse(canvas.width() - 28, 8, 18, 18)
        painter.setPen(QColor("#111418"))
        painter.drawText(canvas.width() - 28, 8, 18, 18, Qt.AlignCenter, "C")
    painter.end()
    return QIcon(canvas)


def placeholder_pixmap(media_type: str) -> QPixmap:
    canvas = QPixmap(240, 135)
    canvas.fill(QColor("#2b3038"))
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor("#5b6472")))
    painter.drawRect(0, 0, canvas.width() - 1, canvas.height() - 1)
    painter.setPen(QColor("#f1f3f5"))
    font = painter.font()
    font.setBold(True)
    font.setPointSize(18)
    painter.setFont(font)
    painter.drawText(canvas.rect(), Qt.AlignCenter, asset_badge(media_type)[0])
    painter.end()
    return canvas


def asset_badge(media_type: str) -> tuple[str, str]:
    badges = {
        "audio": ("AUD", "#7864d8"),
        "video": ("VID", "#2d80b3"),
        "image": ("IMG", "#c46a27"),
    }
    return badges.get(media_type, ("FILE", "#69707a"))
