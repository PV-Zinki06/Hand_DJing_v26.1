"""
ConMusic UI - Kid-friendly neon design for Children's Day experience.

Pages:
- Picker: choose mode (Rhythm / Free DJ), difficulty, and songs.
- Monitor: StageWidget (camera + notes/effects at 60fps) and a HUD panel.
- Result: rank, stats, retry, sync calibration.
"""

import bisect
import glob
import math
import os
import random
import time
import zlib

from PySide6 import QtCore, QtGui, QtWidgets

import chart
import core
import game


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MUSIC_DIR = os.path.join(PROJECT_ROOT, "music")
BG_PATH = os.path.join(PROJECT_ROOT, "assets", "bg_space.svg").replace(os.sep, "/")
SONG_EMOJIS = ["🎵", "🎶", "🎧", "🎤", "🎹", "🥁", "🎸", "🎺", "🎷", "📀"]

CYAN = "#00E5FF"
PINK = "#FF2A6D"
PURPLE = "#B28DFF"
GOLD = "#FFE066"
HAND_COLORS = {"left": QtGui.QColor(CYAN), "right": QtGui.QColor(PINK)}
JUDGE_STYLE = {
    "perfect": ("PERFECT", QtGui.QColor(GOLD)),
    "great": ("GREAT", QtGui.QColor(CYAN)),
    "good": ("GOOD", QtGui.QColor(PURPLE)),
    "miss": ("MISS", QtGui.QColor("#FF5A5A")),
}
HAND_CONNECTIONS = [
    (0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8),
    (5, 9), (9, 10), (10, 11), (11, 12), (9, 13), (13, 14), (14, 15),
    (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17),
]
DIR_ANGLE = {"up": 0.0, "right": 90.0, "down": 180.0, "left": 270.0}
COMBO_MILESTONES = (10, 25, 50, 100, 150, 200)

ENCOURAGE_MESSAGES = [
    "손가락을 쫙 펴보세요!",
    "양손을 멀리 벌리면 엄청 빨라져요!",
    "우와, 멋진 디제잉이에요!",
    "두 음악이 완벽하게 섞이고 있어요!",
    "손에서 마법 불빛이 나와요!",
    "엄지와 검지 간격을 조절해보세요!",
]


def _font(size, bold=True, family=None):
    f = QtGui.QFont(family or "Apple SD Gothic Neo")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def _fmt_time(sec):
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


# --- Cute circular gauge ---
class CircularGauge(QtWidgets.QWidget):
    def __init__(self, title="", color=CYAN, max_value=2.0):
        super().__init__()
        self.title = title
        self.color = QtGui.QColor(color)
        self.max_value = max_value
        self.value = 0.0
        self.setMinimumSize(150, 190)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )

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
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)

        rect = self.rect()
        side = min(rect.width(), rect.height() - 40)
        cx = rect.width() / 2
        cy = side / 2 + 20

        r = (side / 2 - 20)

        # Soft glow halo
        painter.setPen(QtCore.Qt.NoPen)
        halo_color = QtGui.QColor(self.color)
        halo_color.setAlpha(30)
        painter.setBrush(halo_color)
        painter.drawEllipse(QtCore.QPointF(cx, cy), r + 15, r + 15)

        # Background track (dark glass)
        pen = QtGui.QPen(QtGui.QColor(30, 30, 40, 150), 16)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)

        # Progress arc (Neon)
        progress = self.value / self.max_value if self.max_value else 0.0
        pen = QtGui.QPen(self.color, 16)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        if progress > 0.01:
            painter.drawArc(
                QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r),
                90 * 16,
                -int(progress * 360 * 16),
            )

        # Digital % in center
        pct = int(progress * 100)
        painter.setPen(QtGui.QColor("#FFFFFF"))
        painter.setFont(_font(max(10, int(r * 0.42)), family="Courier New"))
        painter.drawText(
            QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r),
            QtCore.Qt.AlignCenter,
            f"{pct}%",
        )

        # Title
        painter.setPen(QtGui.QColor("#8C9BAB"))
        painter.setFont(_font(14))
        painter.drawText(
            QtCore.QRectF(0, rect.height() - 32, rect.width(), 28),
            QtCore.Qt.AlignCenter,
            self.title,
        )


# --- Stage: camera frame + game layer ---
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
                                 "color": color, "seed": random.random() * 6.28})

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
        p.fillRect(self.rect(), QtGui.QColor("#0A0F1E"))

        R = self.frame_rect()
        if self.frame is not None:
            p.drawImage(R, self.frame)

        if self.mode == "rhythm" and self.rhythm is not None:
            p.fillRect(R, QtGui.QColor(5, 8, 24, 110))  # dim camera so notes pop
            now = core.song_time()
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
            if age > 0.35:
                continue
            fade = 1.0 - age / 0.35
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
                dur = 0.4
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
                dur = 0.65
                if age > dur:
                    continue
                k = age / dur
                text, col = JUDGE_STYLE[e["judge"]]
                col = QtGui.QColor(col)
                col.setAlphaF(1.0 - k * k)
                size = R.height() * (0.05 if e["judge"] != "perfect" else 0.06)
                p.setFont(_font(max(10, size * (1.0 + 0.25 * (1 - k)))))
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
            p.setFont(_font(R.height() * (0.18 + 0.06 * frac)))
            p.setPen(QtGui.QColor(255, 255, 255, int(255 * min(1.0, frac * 1.5))))
            p.drawText(R, QtCore.Qt.AlignCenter, str(n))
            p.setFont(_font(R.height() * 0.04))
            p.setPen(QtGui.QColor(CYAN))
            p.drawText(R.adjusted(0, R.height() * 0.28, 0, 0), QtCore.Qt.AlignCenter,
                       "같은 색 손가락으로 블록을 콕! 화살표는 그 방향으로 슥!")
        elif now < 0.7:
            p.setFont(_font(R.height() * 0.16))
            p.setPen(QtGui.QColor(GOLD))
            p.drawText(R, QtCore.Qt.AlignCenter, "GO!")

        # Combo
        if g.combo >= 3:
            box = QtCore.QRectF(R.x(), R.y() + R.height() * 0.02, R.width(), R.height() * 0.12)
            p.setFont(_font(R.height() * 0.075))
            p.setPen(QtGui.QColor(255, 255, 255, 235))
            p.drawText(box, QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop, f"{g.combo}")
            p.setFont(_font(R.height() * 0.026))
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
        p.setFont(_font(R.height() * 0.045, family="Courier New"))
        p.setPen(QtGui.QColor(255, 255, 255, 220))
        p.drawText(R.adjusted(0, 12, -20, 0), QtCore.Qt.AlignRight | QtCore.Qt.AlignTop,
                   _fmt_time(info["time_left"]))

        # Mission card (top-center) with time and hold bars
        if info.get("mission"):
            w, h = min(R.width() * 0.62, 560), R.height() * 0.13
            box = QtCore.QRectF(R.center().x() - w / 2, R.y() + 14, w, h)
            p.setPen(QtGui.QPen(QtGui.QColor(CYAN), 2))
            p.setBrush(QtGui.QColor(10, 12, 30, 190))
            p.drawRoundedRect(box, 14, 14)
            p.setFont(_font(h * 0.26))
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
        p.setFont(_font(R.height() * (0.09 + 0.02 * (1 - k))))
        box = QtCore.QRectF(R.x(), R.y() + R.height() * 0.62, R.width(), R.height() * 0.18)
        p.setPen(QtGui.QColor(0, 0, 0, int(150 * (1 - k))))
        p.drawText(box.translated(3, 3), QtCore.Qt.AlignCenter, text)
        p.setPen(color)
        p.drawText(box, QtCore.Qt.AlignCenter, text)

    def _paint_hand_warning(self, p, R):
        if self.frame is None:
            p.setFont(_font(22))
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
            p.setFont(_font(24))
            p.setPen(QtGui.QColor(PINK))
            p.drawText(box.adjusted(0, 10, 0, -h / 2), QtCore.Qt.AlignCenter, "손 인식이 안 돼요")
            p.setFont(_font(16))
            p.setPen(QtGui.QColor(CYAN))
            p.drawText(box.adjusted(0, h / 2 - 6, 0, -10), QtCore.Qt.AlignCenter, "두 손을 화면에 보여주세요!")
        elif self.hands_count == 1 and self.mode == "dj":
            p.setFont(_font(16))
            p.setPen(QtGui.QColor(GOLD))
            p.drawText(R.adjusted(0, 0, 0, -22), QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom,
                       "✋ 한 손만 보여요 — 속도 조절은 양손이 필요해요")


# --- Song card button ---
class SongCard(QtWidgets.QPushButton):
    def __init__(self, path, emoji):
        super().__init__()
        self.path = path
        self.emoji = emoji
        self.track = 0  # 0=none, 1=track1, 2=track2
        self._name = os.path.splitext(os.path.basename(path))[0]
        self.setMinimumSize(200, 150)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
        self.refresh()

    def refresh(self, rhythm=False):
        if self.track and rhythm:
            badge = "  ✔ 선택"
        elif self.track:
            badge = f" [CH {self.track}]"
        else:
            badge = ""
        self.setText(f"{self.emoji}\n{self._name}{badge}")
        self.setProperty("track", str(self.track))
        self.style().unpolish(self)
        self.style().polish(self)


# --- Background loader (WAV decode, beat analysis, filtering) ---
class LoaderThread(QtCore.QThread):
    loaded = QtCore.Signal(object)
    failed = QtCore.Signal(str)

    def __init__(self, job):
        super().__init__()
        self.job = job

    def run(self):
        try:
            job = self.job
            if job["mode"] == "rhythm":
                path = job["paths"][0]
                sr, audio = core.load_mono(path)
                analysis = chart.load_or_analyze(path, audio[:, 0], sr)
                duration = len(audio) / sr
                stage = job["stage_seconds"]
                if stage <= 0 or stage >= duration:
                    stage_end = duration  # full song: it already ends naturally
                else:
                    # End on the bar line closest to the configured time.
                    stage_end = chart.snap_stage_end(analysis, float(stage), duration)
                    print(f"스테이지 길이: 설정 {stage:.0f}초 → 마디 끝 {stage_end:.2f}초")
                seed = zlib.crc32(os.path.basename(path).encode("utf-8"))
                notes = chart.generate_notes(
                    analysis, job["difficulty"], start=2.0, end=stage_end - 3.5, seed=seed
                )
                if not notes:
                    raise RuntimeError("이 노래에서는 박자를 찾지 못했어요.")
                self.loaded.emit({
                    **job, "sr": sr, "clean": audio, "muffled": core.muffle(audio, sr),
                    "analysis": analysis, "notes": notes, "stage_end": stage_end,
                })
            else:
                sr1, a1 = core.load_mono(job["paths"][0])
                sr2, a2 = core.load_mono(job["paths"][1])
                a2 = core.resample_to(a2, sr2, sr1)
                self.loaded.emit({**job, "sr": sr1, "a1": a1, "a2": a2})
        except Exception as e:
            self.failed.emit(str(e))


# --- Main Window ---
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("손으로 연주해요!")
        self.setGeometry(100, 100, 1200, 800)

        self.stack = QtWidgets.QStackedWidget()
        self.setCentralWidget(self.stack)

        cfg = core.load_config()
        self.dj_stage_seconds = float(cfg.get("dj_stage_seconds", 90))
        self.rhythm_stage_seconds = float(cfg.get("rhythm_stage_seconds", 90))
        self.input_offset_ms = int(cfg.get("input_offset_ms", 0))

        # State
        self.mode = "rhythm"
        self.difficulty = "easy"
        self.video_thread = None
        self.loader = None
        self.session_active = False
        self.session_job = None
        self.session_start = 0.0
        self.selected = [None, None]
        self.msg_idx = 0
        self.rhythm = None
        self.missions = game.MissionManager()
        self.last_result = None

        self.status_timer = QtCore.QTimer(self)
        self.status_timer.setInterval(100)
        self.status_timer.timeout.connect(self.refresh_status)

        self.frame_timer = QtCore.QTimer(self)
        self.frame_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self.frame_timer.setInterval(16)
        self.frame_timer.timeout.connect(self._rhythm_tick)

        self.encourage_timer = QtCore.QTimer(self)
        self.encourage_timer.setInterval(3500)
        self.encourage_timer.timeout.connect(self._rotate_message)

        self._build_picker_page()
        self._build_monitor_page()
        self._build_result_page()
        self.apply_theme()
        self._set_mode("rhythm")

        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Escape), self, self._on_escape)
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Left), self, lambda: self._nudge_offset(-10))
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Right), self, lambda: self._nudge_offset(10))

    def closeEvent(self, event):
        self._teardown()
        if self.loader is not None:
            self.loader.wait(5000)
        event.accept()

    # ---------- Page 1: Song picker ----------
    def _build_picker_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(40, 28, 40, 28)
        lay.setSpacing(14)

        title = QtWidgets.QLabel("🚀 우주 DJ 마스터")
        title.setObjectName("BigTitle")
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)

        # Mode selector
        mode_row = QtWidgets.QHBoxLayout()
        mode_row.setSpacing(14)
        self.mode_group = QtWidgets.QButtonGroup(self)
        self.mode_buttons = {}
        for key, text in (("rhythm", "🎵 리듬 게임\n박자에 맞춰 블록을 콕!"),
                          ("dj", "🎛️ 프리 DJ\n두 곡을 손으로 믹싱")):
            b = QtWidgets.QPushButton(text)
            b.setObjectName("ModeBtn")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._set_mode(k))
            self.mode_group.addButton(b)
            self.mode_buttons[key] = b
            mode_row.addWidget(b)
        lay.addLayout(mode_row)

        # Difficulty selector (Rhythm only)
        self.diff_host = QtWidgets.QWidget()
        diff_row = QtWidgets.QHBoxLayout(self.diff_host)
        diff_row.setContentsMargins(0, 0, 0, 0)
        diff_row.setSpacing(10)
        diff_row.addStretch(1)
        lbl = QtWidgets.QLabel("난이도")
        lbl.setObjectName("PanelTitle")
        diff_row.addWidget(lbl)
        self.diff_group = QtWidgets.QButtonGroup(self)
        self.diff_buttons = {}
        for key in ("easy", "normal", "hard"):
            b = QtWidgets.QPushButton(chart.DIFFICULTIES[key]["label"])
            b.setObjectName("DiffBtn")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=key: self._set_difficulty(k))
            self.diff_group.addButton(b)
            self.diff_buttons[key] = b
            diff_row.addWidget(b)
        diff_row.addStretch(1)
        self.diff_buttons[self.difficulty].setChecked(True)
        lay.addWidget(self.diff_host)

        self.subtitle = QtWidgets.QLabel("")
        self.subtitle.setObjectName("SubTitle")
        self.subtitle.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.subtitle)

        # Song grid
        grid_host = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(grid_host)
        grid.setSpacing(16)

        songs = sorted(glob.glob(os.path.join(MUSIC_DIR, "*.wav")))
        named = [s for s in songs if " - " in os.path.basename(s)]
        songs = named or songs

        self.song_cards = []
        cols = 3
        for i, path in enumerate(songs):
            card = SongCard(path, SONG_EMOJIS[i % len(SONG_EMOJIS)])
            card.clicked.connect(lambda _=False, c=card: self._on_card_clicked(c))
            grid.addWidget(card, i // cols, i % cols)
            self.song_cards.append(card)

        lay.addWidget(grid_host, 1)

        # Bottom bar
        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(14)
        self.status_label = QtWidgets.QLabel("")
        self.status_label.setObjectName("StatusLabel")
        bottom.addWidget(self.status_label, 1)

        self.btn_random = QtWidgets.QPushButton("랜덤 뽑기")
        self.btn_random.setObjectName("BtnRandom")
        self.btn_random.clicked.connect(self._pick_random)
        bottom.addWidget(self.btn_random)

        self.btn_start = QtWidgets.QPushButton("게임 시작!")
        self.btn_start.setObjectName("BtnStart")
        self.btn_start.setEnabled(False)
        self.btn_start.clicked.connect(self.start_control)
        bottom.addWidget(self.btn_start)

        lay.addLayout(bottom)
        self.stack.addWidget(page)

    def _needed(self):
        return 1 if self.mode == "rhythm" else 2

    def _set_mode(self, mode):
        self.mode = mode
        self.mode_buttons[mode].setChecked(True)
        self.diff_host.setVisible(mode == "rhythm")
        self.subtitle.setText(
            "노래 한 곡을 골라요! 블록이 박자에 맞춰 날아와요."
            if mode == "rhythm" else "신나는 음악 두 곡을 골라봐요!"
        )
        self.btn_start.setText("게임 시작!" if mode == "rhythm" else "디제잉 시작!")
        if mode == "rhythm" and self.selected[1] is not None:
            self.selected[1].track = 0
            self.selected[1] = None
        self._refresh_cards()

    def _set_difficulty(self, key):
        self.difficulty = key
        self.diff_buttons[key].setChecked(True)

    def _refresh_cards(self):
        for c in self.song_cards:
            c.refresh(rhythm=self.mode == "rhythm")
        self._refresh_picker_status()

    def _on_card_clicked(self, card):
        if self.mode == "rhythm":
            if self.selected[0] is not None and self.selected[0] is not card:
                self.selected[0].track = 0
            card.track = 0 if card.track else 1
            self.selected = [card if card.track else None, None]
        elif card.track != 0:
            self.selected[card.track - 1] = None
            card.track = 0
        elif self.selected[0] is None:
            card.track = 1
            self.selected[0] = card
        elif self.selected[1] is None:
            card.track = 2
            self.selected[1] = card
        else:
            old = self.selected[0]
            old.track = 0
            self.selected = [self.selected[1], card]
            self.selected[0].track = 1
            card.track = 2
        self._refresh_cards()

    def _pick_random(self):
        for c in self.song_cards:
            c.track = 0
        self.selected = [None, None]
        need = self._needed()
        if len(self.song_cards) >= need:
            for i, c in enumerate(random.sample(self.song_cards, need)):
                c.track = i + 1
                self.selected[i] = c
        self._refresh_cards()

    def _refresh_picker_status(self):
        n = sum(1 for s in self.selected if s is not None)
        need = self._needed()
        if n >= need:
            self.status_label.setText("준비 완료! 시작 버튼을 누르세요.")
        else:
            self.status_label.setText(f"🎼  {n} / {need}  골랐어요")
        self.btn_start.setEnabled(n >= need and self.loader is None)

    # ---------- Page 2: Monitor ----------
    def _build_monitor_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(page)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(18)

        # Left: stage + message + stop
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(12)

        self.banner_label = QtWidgets.QLabel("🔥 라이브 믹싱 중")
        self.banner_label.setObjectName("BigTitle")
        self.banner_label.setAlignment(QtCore.Qt.AlignCenter)
        left.addWidget(self.banner_label)

        self.stage = StageWidget()
        left.addWidget(self.stage, 1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(12)
        self.message_label = QtWidgets.QLabel("카메라에 양손을 보여주세요!")
        self.message_label.setObjectName("EncourageLabel")
        bottom.addWidget(self.message_label, 1)

        self.btn_stop = QtWidgets.QPushButton("그만하기")
        self.btn_stop.setObjectName("BtnStop")
        self.btn_stop.clicked.connect(lambda: self.finish_session(completed=False))
        bottom.addWidget(self.btn_stop)
        left.addLayout(bottom)

        lay.addLayout(left, 3)

        # Right: HUD
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(14)

        score_row = QtWidgets.QHBoxLayout()
        self.score_label = QtWidgets.QLabel("SCORE: 0")
        self.score_label.setObjectName("ScoreLabel")
        self.combo_label = QtWidgets.QLabel("COMBO: 0x")
        self.combo_label.setObjectName("ComboLabel")
        score_row.addWidget(self.score_label)
        score_row.addWidget(self.combo_label)
        right.addLayout(score_row)

        self.mission_label = QtWidgets.QLabel("")
        self.mission_label.setObjectName("MissionLabel")
        self.mission_label.setWordWrap(True)
        self.mission_label.setAlignment(QtCore.Qt.AlignCenter)
        right.addWidget(self.mission_label)

        self.gauge_title = QtWidgets.QLabel("볼륨 다이얼")
        self.gauge_title.setObjectName("PanelTitle")
        right.addWidget(self.gauge_title)

        vol_row = QtWidgets.QHBoxLayout()
        vol_row.setSpacing(12)
        self.gauge_vol1 = CircularGauge(title="트랙 1", color=CYAN, max_value=2.0)
        self.gauge_vol2 = CircularGauge(title="트랙 2", color=PINK, max_value=2.0)
        vol_row.addWidget(self.gauge_vol1)
        vol_row.addWidget(self.gauge_vol2)
        right.addLayout(vol_row)

        self.speed_title = QtWidgets.QLabel("재생 속도")
        self.speed_title.setObjectName("PanelTitle")
        right.addWidget(self.speed_title)

        self.speed_label = QtWidgets.QLabel("보통")
        self.speed_label.setObjectName("SpeedBig")
        self.speed_label.setAlignment(QtCore.Qt.AlignCenter)
        self.speed_label.setWordWrap(True)
        right.addWidget(self.speed_label)

        self.tip_label = QtWidgets.QLabel("")
        self.tip_label.setObjectName("TipCard")
        self.tip_label.setWordWrap(True)
        right.addWidget(self.tip_label)

        right.addStretch(1)

        lay.addLayout(right, 1)
        self.stack.addWidget(page)

    def _configure_monitor(self, mode):
        if mode == "rhythm":
            diff = chart.DIFFICULTIES[self.difficulty]["label"]
            self.banner_label.setText(f"🎵 리듬 스테이지 · {diff}")
            self.gauge_title.setText("믹스 상태")
            self.gauge_vol1.configure("그루브", PURPLE, 1.0)
            self.gauge_vol2.configure("정확도", GOLD, 1.0)
            self.speed_title.setText("판정")
            self.tip_label.setText(
                "💡 팁\n"
                "• 파란 블록 = 왼손, 빨간 블록 = 오른손\n"
                "• 원이 블록에 딱 닿을 때 콕!\n"
                "• 화살표 블록은 그 방향으로 슥 베기\n"
                "• 미스하면 음악이 먹먹해져요\n"
                "• ← → 키: 싱크 조정 · ESC: 그만하기"
            )
            self.message_label.setText("카운트다운이 끝나면 시작해요!")
        else:
            self.banner_label.setText("🔥 라이브 믹싱 중")
            self.gauge_title.setText("볼륨 다이얼")
            self.gauge_vol1.configure("트랙 1", CYAN, 2.0)
            self.gauge_vol2.configure("트랙 2", PINK, 2.0)
            self.speed_title.setText("재생 속도")
            self.tip_label.setText(
                "💡 팁\n"
                "• 엄지와 검지로 볼륨 조절\n"
                "• 양손을 벌려서 속도 조절\n"
                "• 미션 자세를 잠깐 유지하면 성공!"
            )
            self.message_label.setText("게임 시작! 양손을 카메라에 보여주세요!")
        self.mission_label.setText("")
        self.mission_label.setStyleSheet("")
        self.score_label.setText("SCORE: 0")
        self.combo_label.setText("COMBO: 0x")
        self.speed_label.setText("")

    def _rotate_message(self):
        self.msg_idx = (self.msg_idx + 1) % len(ENCOURAGE_MESSAGES)
        self.message_label.setText(ENCOURAGE_MESSAGES[self.msg_idx])

    # ---------- Page 3: Result ----------
    def _build_result_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(16)

        self.result_title = QtWidgets.QLabel("🔥 스테이지 클리어 🔥")
        self.result_title.setObjectName("BigTitle")
        self.result_title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.result_title)

        self.result_rank_label = QtWidgets.QLabel("")
        self.result_rank_label.setObjectName("ResultRank")
        self.result_rank_label.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.result_rank_label)

        self.result_score_label = QtWidgets.QLabel("")
        self.result_score_label.setObjectName("ResultScore")
        self.result_score_label.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.result_score_label)

        self.result_detail_label = QtWidgets.QLabel("")
        self.result_detail_label.setObjectName("ResultDetail")
        self.result_detail_label.setAlignment(QtCore.Qt.AlignCenter)
        self.result_detail_label.setWordWrap(True)
        lay.addWidget(self.result_detail_label)

        self.btn_calib = QtWidgets.QPushButton("")
        self.btn_calib.setObjectName("BtnRandom")
        self.btn_calib.clicked.connect(self._apply_calibration)
        lay.addWidget(self.btn_calib, 0, QtCore.Qt.AlignHCenter)

        lay.addStretch(1)

        row = QtWidgets.QHBoxLayout()
        row.addStretch(1)
        btn_retry = QtWidgets.QPushButton("한 번 더!")
        btn_retry.setObjectName("BtnRestart")
        btn_retry.clicked.connect(self.retry)
        row.addWidget(btn_retry)
        btn_home = QtWidgets.QPushButton("메인 메뉴로")
        btn_home.setObjectName("BtnRandom")
        btn_home.clicked.connect(self.go_home)
        row.addWidget(btn_home)
        row.addStretch(1)
        lay.addLayout(row)

        self.stack.addWidget(page)

    def go_home(self):
        self.stack.setCurrentIndex(0)
        self.showNormal()
        self._refresh_picker_status()

    def retry(self):
        if self.session_job:
            self._start_job(dict(self.session_job))

    # ---------- Session control ----------
    def start_control(self):
        need = self._needed()
        if sum(1 for s in self.selected if s is not None) < need or self.loader is not None:
            return
        job = {
            "mode": self.mode,
            "difficulty": self.difficulty,
            "paths": [s.path for s in self.selected[:need]],
            "names": [s._name for s in self.selected[:need]],
            "stage_seconds": self.rhythm_stage_seconds,
        }
        self._start_job(job)

    def _start_job(self, job):
        self.session_job = job
        self.loader = LoaderThread(job)
        self.loader.loaded.connect(self._on_loaded)
        self.loader.failed.connect(self._on_load_failed)
        self.loader.finished.connect(self._on_loader_finished)
        self.btn_start.setEnabled(False)
        self.status_label.setText("🎧 음악을 분석하고 있어요... 잠깐만요!")
        self.result_title.setText("🎧 불러오는 중...")
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        self.loader.start()

    def _on_loader_finished(self):
        QtWidgets.QApplication.restoreOverrideCursor()
        self.loader = None
        self._refresh_picker_status()

    def _on_load_failed(self, msg):
        QtWidgets.QMessageBox.warning(self, "앗!", f"노래를 불러오지 못했어요.\n\n({msg})")
        self.stack.setCurrentIndex(0)

    def _on_loaded(self, data):
        try:
            if data["mode"] == "rhythm":
                core.set_mix(1.0, 0.0)
                core.start_rhythm_stream(
                    data["sr"], data["clean"], data["muffled"],
                    lead_in=3.0, stop_at=data["stage_end"],
                )
            else:
                core.reset_gesture_state()
                core.start_audio_stream(data["sr"], data["a1"], data["a2"])
        except Exception as e:
            QtWidgets.QMessageBox.warning(
                self,
                "오디오 오류",
                "오디오 출력 장치를 열 수 없습니다.\n"
                f"시스템 오디오 설정을 확인한 뒤 다시 시도해주세요.\n\n({e})",
            )
            self.stack.setCurrentIndex(0)
            return

        mode = data["mode"]
        self._configure_monitor(mode)
        self.video_thread = core.VideoThread(mode=mode)
        self.video_thread.frame_ready.connect(self.stage.set_frame)

        if mode == "rhythm":
            cfg = chart.DIFFICULTIES[data["difficulty"]]
            self.rhythm = game.RhythmGame(data["notes"], cfg)
            beats = [b for b in data["analysis"]["beats"] if b <= data["stage_end"]]
            self.stage.reset("rhythm", self.rhythm, beats, data["stage_end"])
            self.video_thread.hands_ready.connect(self._on_hands)
            self._rhythm_started = False
            self.frame_timer.start()
            core.play_sfx("start")
        else:
            self.rhythm = None
            self.missions.reset()
            self.stage.reset("dj")
            self.encourage_timer.start()
            self.msg_idx = 0

        self.video_thread.start()
        self.session_active = True
        self.session_start = time.monotonic()
        self.status_timer.start()
        self.stack.setCurrentIndex(1)
        self.showMaximized()

    def _teardown(self):
        self.session_active = False
        self.status_timer.stop()
        self.frame_timer.stop()
        self.encourage_timer.stop()
        if self.video_thread:
            # Late queued signals are ignored by the session_active guards
            self.video_thread.stop()
            self.video_thread = None
        core.stop_audio_stream()

    def _on_escape(self):
        if self.session_active:
            self.finish_session(completed=False)

    def finish_session(self, completed):
        if not self.session_active:
            return
        mode = self.session_job["mode"]
        self._teardown()

        self.btn_calib.hide()
        if mode == "rhythm":
            g = self.rhythm
            acc = g.final_accuracy() if completed else g.accuracy()
            letter, name = game.rank_for(acc)
            full_combo = completed and g.counts["miss"] == 0 and g.total > 0
            self.result_title.setText("🔥 스테이지 클리어 🔥" if completed else "⏸ 스테이지 중단")
            if completed:
                self.result_rank_label.setText(f"{letter}  ·  {name}" + ("\n✨ FULL COMBO ✨" if full_combo else ""))
            else:
                self.result_rank_label.setText("끝까지 플레이하면 랭크가 나와요! 🎵")
            self.result_score_label.setText(f"점수 {g.score:,}  ·  정확도 {acc * 100:.1f}%")
            c = g.counts
            med_ms = g.median_error() * 1000
            timing = "딱 맞음" if abs(med_ms) < 20 else ("조금 늦게 침" if med_ms > 0 else "조금 빨리 침")
            self.result_detail_label.setText(
                f"PERFECT {c['perfect']}   GREAT {c['great']}   GOOD {c['good']}   MISS {c['miss']}\n"
                f"최대 콤보 {g.max_combo} / {g.total}   ·   평균 타이밍 {med_ms:+.0f}ms ({timing})"
            )
            if len(g.errors) >= 10 and abs(med_ms) >= 20:
                self._calib_target = int(round(self.input_offset_ms + med_ms))
                self.btn_calib.setText(
                    f"🎯 싱크 자동 보정 적용 ({self.input_offset_ms:+d}ms → {self._calib_target:+d}ms)"
                )
                self.btn_calib.show()
        else:
            m = self.missions
            ratio = m.success_ratio()
            letter, name = game.rank_for(ratio)
            self.result_title.setText("🔥 스테이지 클리어 🔥" if completed else "⏸ 스테이지 중단")
            self.result_rank_label.setText(
                f"{letter}  ·  {name}" if completed else "끝까지 플레이하면 랭크가 나와요! 🎛️"
            )
            self.result_score_label.setText(f"점수 {m.score:,}")
            self.result_detail_label.setText(
                f"미션 성공 {m.success} / {m.total}  ({ratio * 100:.0f}%)   ·   최대 콤보 {m.max_combo}"
            )

        self.stack.setCurrentIndex(2)
        self.gauge_vol1.setValue(0.0)
        self.gauge_vol2.setValue(0.0)

    def _apply_calibration(self):
        self.input_offset_ms = int(getattr(self, "_calib_target", self.input_offset_ms))
        core.save_config_value("input_offset_ms", self.input_offset_ms)
        self.btn_calib.setText(f"✅ 싱크 보정 저장됨 ({self.input_offset_ms:+d}ms)")

    def _nudge_offset(self, delta):
        if not self.session_active or self.session_job["mode"] != "rhythm":
            return
        self.input_offset_ms += delta
        core.save_config_value("input_offset_ms", self.input_offset_ms)
        self.message_label.setText(
            f"🎚️ 싱크 {self.input_offset_ms:+d}ms (판정이 늦으면 →, 이르면 ←)"
        )

    # ---------- Rhythm loop ----------
    def _judge_time(self, t_mono):
        return core.song_time_at(t_mono) - self.input_offset_ms / 1000.0

    @QtCore.Slot(object)
    def _on_hands(self, payload):
        if not self.session_active or self.rhythm is None:
            return
        self.stage.set_hands(payload)
        self.rhythm.aspect = payload.get("aspect", self.rhythm.aspect)
        t = self._judge_time(payload["t"])
        for side in ("left", "right"):
            if side in payload:
                x, y = payload[side]["tip"]
                for ev in self.rhythm.process_hand(side, x, y, t):
                    self._on_judge(ev)

    def _on_judge(self, ev):
        judge = ev["judge"]
        self.stage.add_judge(ev["note"], judge)
        if judge == "miss":
            return
        combo = ev["combo"]
        if combo in COMBO_MILESTONES:
            core.play_sfx("combo")
            self.stage.show_banner(f"{combo} COMBO!")
        else:
            core.play_sfx("perfect" if judge == "perfect" else "hit")

    def _rhythm_tick(self):
        if not self.session_active or self.rhythm is None:
            return
        for ev in self.rhythm.update(self._judge_time(time.monotonic())):
            self._on_judge(ev)
        if not self._rhythm_started and core.song_time() >= 0:
            self._rhythm_started = True
            self.message_label.setText("🎵 박자에 맞춰 블록을 콕! 미스하면 음악이 먹먹해져요")
        # Groove drives the clean ↔ muffled mix
        gv = min(1.0, self.rhythm.groove / 0.8)
        core.set_mix(0.25 + 0.75 * gv, 1.0 - gv)
        self.stage.update()

    # ---------- HUD refresh (10Hz) ----------
    def refresh_status(self):
        if not self.session_active:
            return
        if self.session_job["mode"] == "rhythm":
            self._refresh_rhythm_hud()
        else:
            self._refresh_dj_hud()

    def _refresh_rhythm_hud(self):
        g = self.rhythm
        self.score_label.setText(f"SCORE: {g.score:,}")
        self.combo_label.setText(f"COMBO: {g.combo}x")
        self.gauge_vol1.setValue(g.groove)
        self.gauge_vol2.setValue(g.accuracy())
        c = g.counts
        self.speed_label.setText(
            f"P {c['perfect']}  ·  GR {c['great']}  ·  GD {c['good']}  ·  M {c['miss']}"
        )
        now = core.song_time()
        self.mission_label.setText(
            f"⏱ {_fmt_time(now)} / {_fmt_time(self.stage.stage_end)}   ·   노트 {g.judged} / {g.total}"
        )
        if core.is_song_finished():
            self.finish_session(completed=True)

    def _refresh_dj_hud(self):
        now = time.monotonic()
        state = core.get_audio_state()
        v1, v2 = state["volume1"], state["volume2"]
        avg = (state["speed1"] + state["speed2"]) / 2.0
        self.stage.hands_count = state["hands"]

        self.gauge_vol1.setValue(v1)
        self.gauge_vol2.setValue(v2)

        # Dynamic combo feedback
        if v1 < 0.2 and v2 < 0.2:
            msg = "볼륨을 높여요! 🔈"
        elif v1 > 1.8 and v2 > 1.8:
            if avg > 1.5: msg = "🔥 폭주 모드! MAX 스피드! 🔥"
            elif avg < 0.8: msg = "💥 엄청난 묵직함! 더블 베이스!"
            else: msg = "🔊 환상의 풀 사운드 콤보!"
        elif v1 > 1.5 and v2 < 0.5: msg = "🎛️ [왼손] 단독 스크래치!"
        elif v2 > 1.5 and v1 < 0.5: msg = "🎛️ [오른손] 파워 터치!"
        else:
            if avg < 0.8: msg = "🐢 느긋한 템포루프~"
            elif avg < 1.3: msg = "🎶 완벽하게 매끄러운 믹싱!"
            elif avg < 1.6: msg = "🚀 템포 상승 중! 달려요!"
            else: msg = "⚡ 빛의 속도! OVERDRIVE!"
        self.speed_label.setText(f"{avg:.2f}x\n{msg}")

        # Missions (single state machine — no stacked timers)
        m = self.missions
        ev = m.update(now, (v1, v2, avg), hands_ok=state["valid"])
        if ev:
            if ev["type"] == "new":
                self.mission_label.setText(ev["mission"]["msg"])
                self.mission_label.setStyleSheet(
                    f"color: {CYAN}; border: 2px solid {CYAN}; background: rgba(0,229,255,0.1);"
                )
            elif ev["type"] == "success":
                self.mission_label.setText(f"✨ PERFECT! 미션 성공! +{ev['gained']} ✨")
                self.mission_label.setStyleSheet(
                    f"color: #FFFFFF; background: {PINK}; border: 2px solid {PINK};"
                )
                core.trigger_perfect_effect()
                core.play_sfx("combo" if m.combo in COMBO_MILESTONES else "perfect")
            elif ev["type"] == "fail":
                self.mission_label.setText(
                    "💦 시간 초과! 콤보 초기화!" if ev["combo_lost"] else "💦 시간 초과! 다음 미션으로!"
                )
                self.mission_label.setStyleSheet("")
        self.score_label.setText(f"SCORE: {m.score:,}")
        self.combo_label.setText(f"COMBO: {m.combo}x")

        elapsed = now - self.session_start
        self.stage.dj_info = {
            "time_left": self.dj_stage_seconds - elapsed,
            "mission": m.mission["msg"] if m.state == "active" else None,
            "mission_time": m.time_left(now) / m.TIME_LIMIT,
            "hold": m.hold_progress(now),
        }
        if elapsed >= self.dj_stage_seconds:
            self.finish_session(completed=True)

    # ---------- Theme ----------
    def apply_theme(self):
        self.setStyleSheet(
            """
            QMainWindow {
                background: #0B0F19;
                border-image: url('%s') 0 0 0 0 stretch stretch;
            }
            QWidget {
                font-family: -apple-system, "Apple SD Gothic Neo",
                    "Malgun Gothic", "Segoe UI", sans-serif;
                color: #E2E8F0;
            }
            QLabel#BigTitle {
                font-size: 40px;
                font-weight: 900;
                color: #00E5FF;
                padding: 6px 0;
                letter-spacing: 4px;
            }
            QLabel#SubTitle {
                font-size: 18px;
                font-weight: 600;
                color: #8C9BAB;
                letter-spacing: 2px;
                padding-bottom: 4px;
            }
            QLabel#StatusLabel {
                font-size: 18px;
                font-weight: 700;
                color: #00E5FF;
                padding: 10px 18px;
                background: rgba(0, 229, 255, 0.1);
                border: 1px solid rgba(0, 229, 255, 0.3);
                border-radius: 12px;
                letter-spacing: 1px;
            }
            QLabel#PanelTitle {
                font-size: 18px;
                font-weight: 800;
                color: #B28DFF;
                letter-spacing: 2px;
                padding: 6px 4px 2px 4px;
            }
            QLabel#ScoreLabel, QLabel#ComboLabel {
                font-size: 22px;
                font-weight: 900;
                color: #FFFFFF;
                padding: 10px 14px;
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #D645FF, stop:1 #00E5FF);
                border-radius: 12px;
            }
            QLabel#MissionLabel {
                font-size: 16px;
                font-weight: 800;
                color: #A0ABC0;
                background: rgba(15, 15, 30, 0.8);
                padding: 14px;
                border-radius: 12px;
                border: 1px dashed #B28DFF;
            }
            QLabel#ResultScore {
                font-size: 34px;
                font-weight: 900;
                color: #00E5FF;
            }
            QLabel#ResultDetail {
                font-size: 20px;
                font-weight: 700;
                color: #A0ABC0;
                line-height: 1.6;
            }
            QLabel#ResultRank {
                font-size: 42px;
                font-weight: 900;
                color: #FF2A6D;
                background: rgba(255, 42, 109, 0.1);
                padding: 26px;
                border-radius: 20px;
                border: 2px solid #FF2A6D;
            }
            QPushButton#BtnRestart {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00E5FF, stop:1 #B28DFF);
                color: #0A0A14;
                border: none;
                border-radius: 20px;
                padding: 18px 40px;
                font-size: 24px;
                font-weight: 900;
            }
            QPushButton#BtnRestart:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #33EEFF, stop:1 #C6A8FF);
            }
            QPushButton#ModeBtn {
                background: rgba(20, 20, 35, 0.6);
                border: 2px solid rgba(255, 255, 255, 0.08);
                border-radius: 18px;
                padding: 16px;
                font-size: 20px;
                font-weight: 800;
                color: #8C9BAB;
            }
            QPushButton#ModeBtn:hover {
                border: 2px solid #B28DFF;
            }
            QPushButton#ModeBtn:checked {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 rgba(0, 229, 255, 0.25), stop:1 rgba(178, 141, 255, 0.25));
                border: 2px solid #00E5FF;
                color: #FFFFFF;
            }
            QPushButton#DiffBtn {
                background: transparent;
                border: 2px solid rgba(178, 141, 255, 0.4);
                border-radius: 14px;
                padding: 8px 24px;
                font-size: 17px;
                font-weight: 800;
                color: #8C9BAB;
            }
            QPushButton#DiffBtn:checked {
                background: #B28DFF;
                border: 2px solid #B28DFF;
                color: #0A0A14;
            }
            QLabel#SpeedBig {
                font-size: 22px;
                font-weight: 900;
                color: #FF2A6D;
                padding: 18px;
                background: rgba(255, 42, 109, 0.1);
                border: 1px solid rgba(255, 42, 109, 0.3);
                border-radius: 16px;
                letter-spacing: 1px;
            }
            QLabel#EncourageLabel {
                font-size: 20px;
                font-weight: 700;
                color: #05D5FF;
                padding: 16px 22px;
                background: rgba(0, 0, 0, 0.4);
                border: 1px solid rgba(5, 213, 255, 0.3);
                border-radius: 12px;
            }
            QLabel#TipCard {
                font-size: 15px;
                font-weight: 500;
                color: #A0ABC0;
                padding: 16px 18px;
                background: rgba(15, 15, 30, 0.6);
                border: 1px solid rgba(255, 255, 255, 0.1);
                border-radius: 12px;
            }
            SongCard {
                background: rgba(20, 20, 35, 0.6);
                border: 2px solid rgba(255, 255, 255, 0.05);
                border-radius: 16px;
                font-size: 16px;
                font-weight: 700;
                color: #8C9BAB;
                padding: 14px;
            }
            SongCard:hover {
                border: 2px solid #00E5FF;
                background: rgba(0, 229, 255, 0.05);
                color: #FFFFFF;
            }
            SongCard[track="1"] {
                background: rgba(0, 229, 255, 0.15);
                border: 2px solid #00E5FF;
                color: #00E5FF;
            }
            SongCard[track="2"] {
                background: rgba(255, 42, 109, 0.15);
                border: 2px solid #FF2A6D;
                color: #FF2A6D;
            }
            QPushButton#BtnStart {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #00E5FF, stop:1 #B28DFF);
                color: #0A0A14;
                border: none;
                border-radius: 20px;
                padding: 18px 40px;
                font-size: 20px;
                font-weight: 900;
                letter-spacing: 2px;
            }
            QPushButton#BtnStart:hover {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #33EEFF, stop:1 #C6A8FF);
            }
            QPushButton#BtnStart:pressed {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #00B3CC, stop:1 #895CFF);
            }
            QPushButton#BtnStart:disabled {
                background: rgba(255, 255, 255, 0.1);
                color: rgba(255, 255, 255, 0.3);
            }
            QPushButton#BtnRandom {
                background: transparent;
                color: #B28DFF;
                border: 2px solid #B28DFF;
                border-radius: 16px;
                padding: 14px 26px;
                font-size: 16px;
                font-weight: 800;
                letter-spacing: 1px;
            }
            QPushButton#BtnRandom:hover {
                background: rgba(178, 141, 255, 0.1);
            }
            QPushButton#BtnStop {
                background: transparent;
                color: #FF2A6D;
                border: 2px solid #FF2A6D;
                border-radius: 16px;
                padding: 14px 28px;
                font-size: 18px;
                font-weight: 800;
                letter-spacing: 1px;
            }
            QPushButton#BtnStop:hover {
                background: rgba(255, 42, 109, 0.1);
            }
            """ % BG_PATH
        )
