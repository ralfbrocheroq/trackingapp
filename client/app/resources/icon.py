"""
The Watchtower icon: a purple shield with a white W.
Drawn in code (no image file), at every size Windows asks for, so it stays sharp.
Used for the window, the taskbar and the tray; tools/make_icon.py renders the same
drawing into the .ico file used by the exe and the installer.
"""

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import (
    QBrush, QColor, QIcon, QImage, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QPolygonF, QTransform,
)

SIZES = (16, 20, 24, 32, 48, 64, 128, 256)

COLOR_TOP = "#7C73F7"       # light purple, top left of the shield
COLOR_BOTTOM = "#3B32C4"    # deep purple, bottom of the shield

# The W, in a 100 x 100 drawing space
W_POINTS = ((27, 31), (38.5, 66), (50, 43), (61.5, 66), (73, 31))


def _shield_path() -> QPainterPath:
    path = QPainterPath()
    path.moveTo(50, 5)
    path.lineTo(88, 19)
    path.lineTo(88, 48)
    path.cubicTo(88, 72, 70, 87, 50, 96)
    path.cubicTo(30, 87, 12, 72, 12, 48)
    path.lineTo(12, 19)
    path.closeSubpath()
    return path


def render_image(size: int) -> QImage:
    """Draws the icon at size x size pixels on a transparent background."""
    image = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)

    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(size / 100.0, size / 100.0)

    shield = _shield_path()
    gradient = QLinearGradient(20, 5, 80, 96)
    gradient.setColorAt(0.0, QColor(COLOR_TOP))
    gradient.setColorAt(1.0, QColor(COLOR_BOTTOM))
    painter.setPen(Qt.NoPen)
    painter.setBrush(QBrush(gradient))
    painter.drawPath(shield)

    if size >= 32:
        # a thin lighter line inside the edge gives the shield some depth
        shrink = QTransform()
        shrink.translate(50, 50)
        shrink.scale(0.86, 0.86)
        shrink.translate(-50, -50)
        edge = QPen(QColor(255, 255, 255, 70))
        edge.setWidthF(1.6)
        edge.setJoinStyle(Qt.RoundJoin)
        painter.setPen(edge)
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(shrink.map(shield))

    stroke = QPen(QColor("white"))
    stroke.setWidthF(10.5 if size <= 24 else 8.5)   # thicker at tiny sizes so it stays readable
    stroke.setCapStyle(Qt.RoundCap)
    stroke.setJoinStyle(Qt.RoundJoin)
    painter.setPen(stroke)
    painter.setBrush(Qt.NoBrush)
    painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in W_POINTS]))

    painter.end()
    return image


def make_icon() -> QIcon:
    """The icon at every size, for windows and the tray. Needs a QApplication to exist first."""
    icon = QIcon()
    for size in SIZES:
        icon.addPixmap(QPixmap.fromImage(render_image(size)))
    return icon