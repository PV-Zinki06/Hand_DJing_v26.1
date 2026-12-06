"""
StageWidget: the camera frame plus the game layer.

Rhythm mode: notes, approach rings, hand skeletons, hit effects, countdown,
combo and progress bar — repainted by MainWindow's 60fps timer, with notes
placed at the song time the player is currently hearing.
DJ mode: mission card and stage timer over the OpenCV-annotated frame,
repainted whenever a new frame arrives.

All positions are normalized frame coordinates (0..1, mirrored camera).
"""

import bisect
import math
import random
import time

from PySide6 import QtCore, QtGui, QtWidgets

import audio
from theme import (
    CYAN, GOLD, HAND_COLORS, JUDGE_STYLE, MONO_FONT, PINK, PURPLE, STAGE_BG,
    fmt_time, font,
)

HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
    (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]
DIR_ANGLE = {"up": 0.0, "right": 90.0, "down": 180.0, "left": 270.0}
HAND_FADE_S = 0.35     # skeleton fades out this long after the last detection
BURST_S = 0.4
JUDGE_TEXT_S = 0.65


class StageWidget(QtWidgets.QWidget):
    """Draws the camera frame and, in Rhythm mode, notes/hands/effects at display rate."""

    def __init__(self):
        super().__init__()
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
        self.setMinimumSize(480, 360)
        self.reset("dj")

    def reset(self, mode, rhythm=None, beats=None, stage_end=0.0):
        self.mode = mode
        self.frame = None
        self.rhythm = rhythm
        self.beats = beats or []
        self.stage_end = stage_end
        self.hands = {}
        self.hands_count = 0
        self.effects = []
        self.banner = None
        self.dj_info = None
        self.update()

    # --- inputs ---
    def set_frame(self, img):
        self.frame = img
        if self.mode != "rhythm":
            self.update()  # rhythm mode repaints on its own 60fps timer

    def set_hands(self, payload):
        now = time.monotonic()
        self.hands_count = 0
        for side in ("left", "right"):
            if side in payload:
                self.hands[side] = (payload[side]["pts"], now)
                self.hands_count += 1

    def add_judge(self, note, judge):
        now = time.monotonic()
        self.effects.append({"kind": "judge", "x": note["x"], "y": note["y"], "t0": now, "judge": judge})
        if judge != "miss":
            color = HAND_COLORS[note["hand"]]
            self.effects.append({"kind": "burst", "x": note["x"], "y": note["y"], "t0": now,
                                 "color": color, "seed": random.random() * math.tau})

    def show_banner(self, text, color=GOLD, dur=1.1):
        self.banner = (text, QtGui.QColor(color), time.monotonic(), dur)

    # --- geometry ---
    def frame_rect(self):
        W, H = self.width(), self.height()
        fw, fh = (self.frame.width(), self.frame.height()) if self.frame else (4, 3)
        s = min(W / fw, H / fh)
        w, h = fw * s, fh * s
        return QtCore.QRectF((W - w) / 2, (H - h) / 2, w, h)

    @staticmethod
    def to_px(R, x, y):
        return QtCore.QPointF(R.x() + x * R.width(), R.y() + y * R.height())

    # --- painting ---
    def paintEvent(self, event):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)

        path = QtGui.QPainterPath()
        path.addRoundedRect(QtCore.QRectF(self.rect()), 24, 24)
        p.setClipPath(path)
        p.fillRect(self.rect(), QtGui.QColor(STAGE_BG))

        R = self.frame_rect()
        if self.frame is not None:
            p.drawImage(R, self.frame)

        if self.mode == "rhythm" and self.rhythm is not None:
            p.fillRect(R, QtGui.QColor(5, 8, 24, 110))  # dim camera so notes pop
            now = audio.song_time()
            self._paint_beat_pulse(p, R, now)
            self._paint_notes(p, R, now)
            self._paint_hands(p, R)
            self._paint_effects(p, R)
            self._paint_rhythm_hud(p, R, now)
        elif self.mode == "dj":
            self._paint_dj_hud(p, R)

        self._paint_banner(p, R)
        self._paint_hand_warning(p, R)
        p.end()

    def _paint_beat_pulse(self, p, R, now):
        if not self.beats:
            return
        i = bisect.bisect_right(self.beats, now) - 1
        if i < 0 or i + 1 >= len(self.beats):
            return
        phase = (now - self.beats[i]) / max(1e-3, self.beats[i + 1] - self.beats[i])
        k = (1.0 - phase) ** 3
        color = QtGui.QColor(PURPLE)
        color.setAlpha(int(40 + 160 * k))
        p.setPen(QtGui.QPen(color, 4 + 10 * k))
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawRoundedRect(R.adjusted(4, 4, -4, -4), 20, 20)

    def _paint_notes(self, p, R, now):
        g = self.rhythm
        appr = g.cfg["approach"]
        base_r = g.radius * R.height()
        notes = g.visible_notes(now)

        # Duo connectors (Beat Saber "double" feel)
        by_t = {}
        for n in notes:
            if n.get("duo"):
                by_t.setdefault(n["t"], []).append(n)
        for pair in by_t.values():
            if len(pair) == 2:
                prog = min(1.0, max(0.0, 1 - (pair[0]["t"] - now) / appr))
                c = QtGui.QColor(255, 255, 255, int(120 * prog))
                p.setPen(QtGui.QPen(c, 3, QtCore.Qt.DashLine))
                p.drawLine(self.to_px(R, pair[0]["x"], pair[0]["y"]), self.to_px(R, pair[1]["x"], pair[1]["y"]))

        # Draw later notes first so the next one to hit is on top
        for n in sorted(notes, key=lambda n: -n["t"]):
            dt = n["t"] - now
            prog = 1.0 - dt / appr
            if prog < 0:
                continue
            ease = 1 - (1 - min(prog, 1.0)) ** 3
            alpha = min(1.0, prog * 4)
            if dt < 0:
                alpha *= max(0.0, 1.0 + dt / 0.2)
            if alpha <= 0:
                continue

            color = QtGui.QColor(HAND_COLORS[n["hand"]])
            center = self.to_px(R, n["x"], n["y"])
            r = base_r * (1.35 if n["kind"] == "slash" else 1.0)

            # Approach ring shrinking onto the note
            if prog < 1.0:
                ring = QtGui.QColor(color)
                ring.setAlphaF(0.85 * alpha)
                p.setPen(QtGui.QPen(ring, 3))
                p.setBrush(QtCore.Qt.NoBrush)
                rr = r * (1.0 + 1.8 * (1.0 - prog))
                p.drawEllipse(center, rr, rr)

            p.save()
            p.translate(center)
            p.setOpacity(alpha)
            s = r * (0.55 + 0.45 * ease) * 0.82
            # glow
            glow = QtGui.QColor(color)
            glow.setAlpha(70)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(glow)
            p.drawRoundedRect(QtCore.QRectF(-s * 1.25, -s * 1.25, s * 2.5, s * 2.5), s * 0.5, s * 0.5)
            # block
            grad = QtGui.QLinearGradient(-s, -s, s, s)
            grad.setColorAt(0, color.lighter(140))
            grad.setColorAt(1, color.darker(160))
            p.setBrush(grad)
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 230), 3))
            p.drawRoundedRect(QtCore.QRectF(-s, -s, 2 * s, 2 * s), s * 0.35, s * 0.35)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor("#FFFFFF"))
            if n["kind"] == "slash":
                p.rotate(DIR_ANGLE[n["dir"]])
                a = s * 0.62
                p.drawPolygon(QtGui.QPolygonF([
                    QtCore.QPointF(0, -a), QtCore.QPointF(a, a * 0.15),
                    QtCore.QPointF(a * 0.45, a * 0.15), QtCore.QPointF(a * 0.45, a * 0.75),
                    QtCore.QPointF(-a * 0.45, a * 0.75), QtCore.QPointF(-a * 0.45, a * 0.15),
                    QtCore.QPointF(-a, a * 0.15),
                ]))
            else:
                p.drawEllipse(QtCore.QPointF(0, 0), s * 0.3, s * 0.3)
            p.restore()

    def _paint_hands(self, p, R):
        now = time.monotonic()
        for side, (pts, t) in list(self.hands.items()):
            age = now - t
            if age > HAND_FADE_S:
                continue
            fade = 1.0 - age / HAND_FADE_S
            color = QtGui.QColor(HAND_COLORS[side])
            color.setAlphaF(0.55 * fade)
            p.setPen(QtGui.QPen(color, 3))
            for a, b in HAND_CONNECTIONS:
                p.drawLine(self.to_px(R, *pts[a]), self.to_px(R, *pts[b]))
            tip = self.to_px(R, *pts[8])
            glow = QtGui.QColor(HAND_COLORS[side])
            glow.setAlphaF(0.35 * fade)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(glow)
            rr = R.height() * 0.045
            p.drawEllipse(tip, rr, rr)
            p.setBrush(QtGui.QColor(255, 255, 255, int(255 * fade)))
            p.drawEllipse(tip, rr * 0.4, rr * 0.4)

    def _paint_effects(self, p, R):
        now = time.monotonic()
        keep = []
        for e in self.effects:
            age = now - e["t0"]
            c = self.to_px(R, e["x"], e["y"])
            if e["kind"] == "burst":
                dur = BURST_S
                if age > dur:
                    continue
                k = age / dur
                col = QtGui.QColor(e["color"])
                col.setAlphaF(1.0 - k)
                rad = R.height() * (0.08 + 0.14 * k)
                p.setPen(QtGui.QPen(col, 6 * (1 - k) + 1))
                p.setBrush(QtCore.Qt.NoBrush)
                p.drawEllipse(c, rad, rad)
                for i in range(10):
                    ang = e["seed"] + i * math.tau / 10
                    r0, r1 = rad * 0.9, rad * (1.25 + 0.4 * k)
                    p.drawLine(QtCore.QPointF(c.x() + math.cos(ang) * r0, c.y() + math.sin(ang) * r0),
                               QtCore.QPointF(c.x() + math.cos(ang) * r1, c.y() + math.sin(ang) * r1))
            else:  # judge text
                dur = JUDGE_TEXT_S
                if age > dur:
                    continue
                k = age / dur
                text, col = JUDGE_STYLE[e["judge"]]
                col = QtGui.QColor(col)
                col.setAlphaF(1.0 - k * k)
                size = R.height() * (0.05 if e["judge"] != "perfect" else 0.06)
                p.setFont(font(max(10, size * (1.0 + 0.25 * (1 - k)))))
                box = QtCore.QRectF(c.x() - 200, c.y() - R.height() * (0.12 + 0.08 * k) - 30, 400, 60)
                p.setPen(QtGui.QColor(0, 0, 0, int(160 * (1 - k))))
                p.drawText(box.translated(2, 2), QtCore.Qt.AlignCenter, text)
                p.setPen(col)
                p.drawText(box, QtCore.Qt.AlignCenter, text)
            keep.append(e)
        self.effects = keep

    def _paint_rhythm_hud(self, p, R, now):
        g = self.rhythm
        # Countdown during lead-in
        if now < 0:
            n = int(math.ceil(-now))
            frac = -now - (n - 1)
            p.setFont(font(R.height() * (0.18 + 0.06 * frac)))
            p.setPen(QtGui.QColor(255, 255, 255, int(255 * min(1.0, frac * 1.5))))
            p.drawText(R, QtCore.Qt.AlignCenter, str(n))
            p.setFont(font(R.height() * 0.04))
            p.setPen(QtGui.QColor(CYAN))
            p.drawText(R.adjusted(0, R.height() * 0.28, 0, 0), QtCore.Qt.AlignCenter,
                       "같은 색 손가락으로 블록을 콕! 화살표는 그 방향으로 슥!")
        elif now < 0.7:
            p.setFont(font(R.height() * 0.16))
            p.setPen(QtGui.QColor(GOLD))
            p.drawText(R, QtCore.Qt.AlignCenter, "GO!")

        # Combo
        if g.combo >= 3:
            box = QtCore.QRectF(R.x(), R.y() + R.height() * 0.02, R.width(), R.height() * 0.12)
            p.setFont(font(R.height() * 0.075))
            p.setPen(QtGui.QColor(255, 255, 255, 235))
            p.drawText(box, QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop, f"{g.combo}")
            p.setFont(font(R.height() * 0.026))
            p.setPen(QtGui.QColor(GOLD))
            p.drawText(box, QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom, "COMBO")

        # Progress bar
        if self.stage_end > 0:
            k = min(1.0, max(0.0, now / self.stage_end))
            bar = QtCore.QRectF(R.x() + 24, R.bottom() - 14, R.width() - 48, 6)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, 40))
            p.drawRoundedRect(bar, 3, 3)
            grad = QtGui.QLinearGradient(bar.topLeft(), bar.topRight())
            grad.setColorAt(0, QtGui.QColor(CYAN))
            grad.setColorAt(1, QtGui.QColor(PINK))
            p.setBrush(grad)
            p.drawRoundedRect(QtCore.QRectF(bar.x(), bar.y(), bar.width() * k, bar.height()), 3, 3)

    def _paint_dj_hud(self, p, R):
        info = self.dj_info
        if not info:
            return
        # Time remaining (top-right)
        p.setFont(font(R.height() * 0.045, family=MONO_FONT))
        p.setPen(QtGui.QColor(255, 255, 255, 220))
        p.drawText(R.adjusted(0, 12, -20, 0), QtCore.Qt.AlignRight | QtCore.Qt.AlignTop,
                   fmt_time(info["time_left"]))

        # Mission card (top-center) with time and hold bars
        if info.get("mission"):
            w, h = min(R.width() * 0.62, 560), R.height() * 0.13
            box = QtCore.QRectF(R.center().x() - w / 2, R.y() + 14, w, h)
            p.setPen(QtGui.QPen(QtGui.QColor(CYAN), 2))
            p.setBrush(QtGui.QColor(10, 12, 30, 190))
            p.drawRoundedRect(box, 14, 14)
            p.setFont(font(h * 0.26))
            p.setPen(QtGui.QColor("#FFFFFF"))
            p.drawText(box.adjusted(10, 0, -10, -h * 0.3), QtCore.Qt.AlignCenter, info["mission"])
            bar = QtCore.QRectF(box.x() + 16, box.bottom() - h * 0.28, box.width() - 32, h * 0.1)
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(255, 255, 255, 40))
            p.drawRoundedRect(bar, 4, 4)
            p.setBrush(QtGui.QColor(PURPLE))
            p.drawRoundedRect(QtCore.QRectF(bar.x(), bar.y(), bar.width() * info["mission_time"], bar.height()), 4, 4)
            if info["hold"] > 0:
                p.setBrush(QtGui.QColor(GOLD))
                p.drawRoundedRect(QtCore.QRectF(bar.x(), bar.y(), bar.width() * info["hold"], bar.height()), 4, 4)

    def _paint_banner(self, p, R):
        if not self.banner:
            return
        text, color, t0, dur = self.banner
        k = (time.monotonic() - t0) / dur
        if k > 1:
            self.banner = None
            return
        color = QtGui.QColor(color)
        color.setAlphaF(1.0 - k ** 3)
        p.setFont(font(R.height() * (0.09 + 0.02 * (1 - k))))
        box = QtCore.QRectF(R.x(), R.y() + R.height() * 0.62, R.width(), R.height() * 0.18)
        p.setPen(QtGui.QColor(0, 0, 0, int(150 * (1 - k))))
        p.drawText(box.translated(3, 3), QtCore.Qt.AlignCenter, text)
        p.setPen(color)
        p.drawText(box, QtCore.Qt.AlignCenter, text)

    def _paint_hand_warning(self, p, R):
        if self.frame is None:
            p.setFont(font(22))
            p.setPen(QtGui.QColor(CYAN))
            p.drawText(R, QtCore.Qt.AlignCenter, "카메라 준비 중... 📷")
            return
        if self.hands_count == 0:
            w, h = 440, 110
            box = QtCore.QRectF(R.center().x() - w / 2, R.bottom() - h - 30, w, h)
            if self.mode == "dj":
                box.moveCenter(R.center())
            p.setPen(QtGui.QPen(QtGui.QColor(PINK), 2))
            p.setBrush(QtGui.QColor(20, 10, 25, 200))
            p.drawRoundedRect(box, 14, 14)
            p.setFont(font(24))
            p.setPen(QtGui.QColor(PINK))
            p.drawText(box.adjusted(0, 10, 0, -h / 2), QtCore.Qt.AlignCenter, "손 인식이 안 돼요")
            p.setFont(font(16))
            p.setPen(QtGui.QColor(CYAN))
            p.drawText(box.adjusted(0, h / 2 - 6, 0, -10), QtCore.Qt.AlignCenter, "두 손을 화면에 보여주세요!")
        elif self.hands_count == 1 and self.mode == "dj":
            p.setFont(font(16))
            p.setPen(QtGui.QColor(GOLD))
            p.drawText(R.adjusted(0, 0, 0, -22), QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom,
                       "✋ 한 손만 보여요 — 속도 조절은 양손이 필요해요")
