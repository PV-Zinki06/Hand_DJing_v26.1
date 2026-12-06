"""
Small reusable widgets: the circular HUD gauge and the song-picker card.
"""

import os

from PySide6 import QtCore, QtGui, QtWidgets

from theme import CYAN, MONO_FONT, font


class CircularGauge(QtWidgets.QWidget):
    """Neon ring that fills clockwise from 12 o'clock, with a % readout."""

    def __init__(self, title="", color=CYAN, max_value=2.0):
        super().__init__()
        self.title = title
        self.color = QtGui.QColor(color)
        self.max_value = max_value
        self.value = 0.0
        self.setMinimumSize(150, 190)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def configure(self, title, color, max_value):
        self.title = title
        self.color = QtGui.QColor(color)
        self.max_value = max_value
        self.value = min(self.value, max_value)
        self.update()

    def setValue(self, value):
        self.value = max(0.0, min(value, self.max_value))
        self.update()

    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)

        rect = self.rect()
        side = min(rect.width(), rect.height() - 40)
        cx = rect.width() / 2
        cy = side / 2 + 20
        r = side / 2 - 20
        ring = QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r)

        # Soft glow halo
        p.setPen(QtCore.Qt.NoPen)
        halo = QtGui.QColor(self.color)
        halo.setAlpha(30)
        p.setBrush(halo)
        p.drawEllipse(QtCore.QPointF(cx, cy), r + 15, r + 15)

        # Background track (dark glass)
        pen = QtGui.QPen(QtGui.QColor(30, 30, 40, 150), 16)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawEllipse(QtCore.QPointF(cx, cy), r, r)

        # Progress arc
        progress = self.value / self.max_value if self.max_value else 0.0
        pen = QtGui.QPen(self.color, 16)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        p.setPen(pen)
        if progress > 0.01:
            p.drawArc(ring, 90 * 16, -int(progress * 360 * 16))

        # Percentage in the center
        p.setPen(QtGui.QColor("#FFFFFF"))
        p.setFont(font(max(10, int(r * 0.42)), family=MONO_FONT))
        p.drawText(ring, QtCore.Qt.AlignCenter, f"{int(progress * 100)}%")

        # Title
        p.setPen(QtGui.QColor("#8C9BAB"))
        p.setFont(font(14))
        p.drawText(QtCore.QRectF(0, rect.height() - 32, rect.width(), 28),
                   QtCore.Qt.AlignCenter, self.title)


class SongCard(QtWidgets.QPushButton):
    """One WAV in the picker grid. `track`: 0 = not selected, 1/2 = DJ channel."""

    def __init__(self, path, emoji):
        super().__init__()
        self.path = path
        self.emoji = emoji
        self.track = 0
        self.name = os.path.splitext(os.path.basename(path))[0]
        self.setMinimumSize(200, 150)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.refresh()

    # Same size hint for every card, so the grid's equal column stretch gives
    # equal columns instead of widening cards with long names.
    def sizeHint(self):
        return QtCore.QSize(200, 150)

    def minimumSizeHint(self):
        return QtCore.QSize(200, 150)

    def refresh(self, rhythm=False):
        if self.track and rhythm:
            badge = "  ✔ 선택"
        elif self.track:
            badge = f" [CH {self.track}]"
        else:
            badge = ""
        # "Artist - Title" on two lines so long names fit the card width.
        label = self.name.replace(" - ", "\n", 1)
        self.setText(f"{self.emoji}\n{label}{badge}")
        # The stylesheet colors cards by this dynamic property; re-polish to apply it.
        self.setProperty("track", str(self.track))
        self.style().unpolish(self)
        self.style().polish(self)
