"""
ConMusic UI - Kid-friendly design for Children's Day experience.

Two pages, both playful:
- Song picker: grid of song cards, pick 2, hit Start.
- Monitor: cute emoji gauges + video with particle effects.
"""

import glob
import os
import random
import time
import wave

from PySide6 import QtCore, QtGui, QtWidgets

import core


MUSIC_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "music"
)
SONG_EMOJIS = ["🎵", "🎶", "🎸", "🎹", "🎤", "🥁", "🎺", "🎻", "🎷", "🪗"]

ENCOURAGE_MESSAGES = [
    "🖐️  손가락을 활짝 펴봐요!",
    "👐  양손을 멀리 벌리면 빨라져요!",
    "✨  멋진 DJ가 됐어요!",
    "🎵  두 노래가 섞이고 있어요!",
    "🌟  손을 마법처럼 흔들어봐요!",
    "💫  엄지랑 검지를 벌려봐요!",
]


# --- Cute circular volume gauge (emoji face inside) ---
class CircularGauge(QtWidgets.QWidget):
    def __init__(self, emoji="😊", title="", color="#4A90E2", max_value=2.0):
        super().__init__()
        self.emoji = emoji
        self.title = title
        self.color = QtGui.QColor(color)
        self.max_value = max_value
        self.value = 0.0
        self.setMinimumSize(180, 220)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )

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

        # Pulse with value
        pulse = 1.0 + self.value * 0.06
        r = (side / 2 - 20) * pulse

        # Soft white halo
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor(255, 255, 255, 200))
        painter.drawEllipse(QtCore.QPointF(cx, cy), r + 10, r + 10)

        # Background track
        pen = QtGui.QPen(QtGui.QColor(230, 225, 245), 14)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.drawEllipse(QtCore.QPointF(cx, cy), r, r)

        # Progress arc
        progress = self.value / self.max_value
        pen = QtGui.QPen(self.color, 14)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(
            QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r),
            90 * 16,
            -int(progress * 360 * 16),
        )

        # Emoji face in center (scales with value a bit)
        font = painter.font()
        font.setPointSize(int(r * 0.75))
        painter.setFont(font)
        painter.drawText(
            QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r),
            QtCore.Qt.AlignCenter,
            self.emoji,
        )

        # Title
        painter.setPen(QtGui.QColor("#3A2F6B"))
        font.setPointSize(15)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QtCore.QRectF(0, rect.height() - 32, rect.width(), 28),
            QtCore.Qt.AlignCenter,
            self.title,
        )


# --- Song card button ---
class SongCard(QtWidgets.QPushButton):
    def __init__(self, path, emoji):
        super().__init__()
        self.path = path
        self.emoji = emoji
        self.track = 0  # 0=none, 1=track1, 2=track2
        self._name = os.path.splitext(os.path.basename(path))[0]
        self.setMinimumSize(200, 170)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
        self.refresh()

    def refresh(self):
        if self.track == 1:
            badge = "  1️⃣"
        elif self.track == 2:
            badge = "  2️⃣"
        else:
            badge = ""
        self.setText(f"{self.emoji}\n{self._name}{badge}")
        self.setProperty("track", str(self.track))
        self.style().unpolish(self)
        self.style().polish(self)


# --- Main Window ---
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("손으로 연주해요!")
        self.setGeometry(100, 100, 1200, 780)

        self.stack = QtWidgets.QStackedWidget()
        self.setCentralWidget(self.stack)

        # State
        self.video_thread = None
        self.session_active = False
        self.session_sr = None
        self.selected = [None, None]
        self.msg_idx = 0
        self.frame_tick = None
        self.frame_count = 0
        self.fps = 0.0

        self.status_timer = QtCore.QTimer(self)
        self.status_timer.setInterval(250)
        self.status_timer.timeout.connect(self.refresh_status)

        self.encourage_timer = QtCore.QTimer(self)
        self.encourage_timer.setInterval(3500)
        self.encourage_timer.timeout.connect(self._rotate_message)

        self._build_picker_page()
        self._build_monitor_page()
        self.apply_theme()

    # ---------- Page 1: Song picker ----------
    def _build_picker_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(40, 32, 40, 32)
        lay.setSpacing(18)

        title = QtWidgets.QLabel("🎵   손으로  연주해요!   🎵")
        title.setObjectName("BigTitle")
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)

        subtitle = QtWidgets.QLabel("좋아하는 노래를  두 곡  골라봐요")
        subtitle.setObjectName("SubTitle")
        subtitle.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(subtitle)

        # Song grid
        grid_host = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(grid_host)
        grid.setSpacing(18)

        songs = sorted(glob.glob(os.path.join(MUSIC_DIR, "*.wav")))
        songs = [s for s in songs if " - " in os.path.basename(s)]
        if not songs:  # fallback — show everything
            songs = sorted(glob.glob(os.path.join(MUSIC_DIR, "*.wav")))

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
        self.status_label = QtWidgets.QLabel("🎼  0 / 2  골랐어요")
        self.status_label.setObjectName("StatusLabel")
        bottom.addWidget(self.status_label, 1)

        self.btn_random = QtWidgets.QPushButton("🎲  랜덤")
        self.btn_random.setObjectName("BtnRandom")
        self.btn_random.clicked.connect(self._pick_random)
        bottom.addWidget(self.btn_random)

        self.btn_start = QtWidgets.QPushButton("🚀  시작해요!")
        self.btn_start.setObjectName("BtnStart")
        self.btn_start.setEnabled(False)
        self.btn_start.clicked.connect(self.start_control)
        bottom.addWidget(self.btn_start)

        lay.addLayout(bottom)
        self.stack.addWidget(page)

    def _on_card_clicked(self, card):
        if card.track != 0:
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
            old.refresh()
            self.selected = [self.selected[1], card]
            self.selected[0].track = 1
            self.selected[0].refresh()
            card.track = 2
        card.refresh()
        self._refresh_picker_status()

    def _pick_random(self):
        for c in self.song_cards:
            c.track = 0
            c.refresh()
        self.selected = [None, None]
        if len(self.song_cards) >= 2:
            picks = random.sample(self.song_cards, 2)
            for i, c in enumerate(picks):
                c.track = i + 1
                self.selected[i] = c
                c.refresh()
        self._refresh_picker_status()

    def _refresh_picker_status(self):
        n = sum(1 for s in self.selected if s is not None)
        if n == 2:
            self.status_label.setText("🎉  준비 완료!  시작 버튼을 눌러봐요!")
        else:
            self.status_label.setText(f"🎼  {n} / 2  골랐어요")
        self.btn_start.setEnabled(n == 2)

    # ---------- Page 2: Monitor ----------
    def _build_monitor_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(page)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(18)

        # Left: video + message + stop
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(12)

        banner = QtWidgets.QLabel("🎶   지금  연주  중!   🎶")
        banner.setObjectName("BigTitle")
        banner.setAlignment(QtCore.Qt.AlignCenter)
        left.addWidget(banner)

        self.video_label = QtWidgets.QLabel()
        self.video_label.setScaledContents(True)
        self.video_label.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
        self.video_label.setStyleSheet(
            "border-radius: 24px; background: #0A0F1E;"
        )
        left.addWidget(self.video_label, 1)

        bottom = QtWidgets.QHBoxLayout()
        bottom.setSpacing(12)
        self.message_label = QtWidgets.QLabel("👋  양손을 카메라에 보여주세요!")
        self.message_label.setObjectName("EncourageLabel")
        bottom.addWidget(self.message_label, 1)

        self.btn_stop = QtWidgets.QPushButton("🛑  그만하기")
        self.btn_stop.setObjectName("BtnStop")
        self.btn_stop.clicked.connect(self.stop_control)
        bottom.addWidget(self.btn_stop)
        left.addLayout(bottom)

        lay.addLayout(left, 3)

        # Right: gauges
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(18)

        vol_title = QtWidgets.QLabel("🔊   소리  크기")
        vol_title.setObjectName("PanelTitle")
        right.addWidget(vol_title)

        vol_row = QtWidgets.QHBoxLayout()
        vol_row.setSpacing(12)
        self.gauge_vol1 = CircularGauge(
            emoji="🐻", title="왼손 트랙", color="#4A90E2", max_value=2.0
        )
        self.gauge_vol2 = CircularGauge(
            emoji="🐰", title="오른손 트랙", color="#F06292", max_value=2.0
        )
        vol_row.addWidget(self.gauge_vol1)
        vol_row.addWidget(self.gauge_vol2)
        right.addLayout(vol_row)

        speed_title = QtWidgets.QLabel("🏃   빠르기")
        speed_title.setObjectName("PanelTitle")
        right.addWidget(speed_title)

        self.speed_label = QtWidgets.QLabel("🐇   보통")
        self.speed_label.setObjectName("SpeedBig")
        self.speed_label.setAlignment(QtCore.Qt.AlignCenter)
        right.addWidget(self.speed_label)

        tip = QtWidgets.QLabel(
            "💡  팁\n"
            "• 엄지와 검지를 벌리면\n   소리가 커져요\n"
            "• 양손을 멀리 벌리면\n   빨라져요"
        )
        tip.setObjectName("TipCard")
        tip.setWordWrap(True)
        right.addWidget(tip)

        right.addStretch(1)

        lay.addLayout(right, 1)
        self.stack.addWidget(page)

    def _rotate_message(self):
        self.msg_idx = (self.msg_idx + 1) % len(ENCOURAGE_MESSAGES)
        self.message_label.setText(ENCOURAGE_MESSAGES[self.msg_idx])

    # ---------- Control ----------
    def start_control(self):
        if not all(self.selected):
            return
        f1 = self.selected[0].path
        f2 = self.selected[1].path
        sr1, a1 = core.load_mono(f1)
        sr2, a2 = core.load_mono(f2)
        if sr1 != sr2:
            QtWidgets.QMessageBox.warning(
                self,
                "앗!",
                "이 두 노래는 같이 연주할 수 없어요.\n"
                "다른 노래를 골라보세요! 🎵",
            )
            return

        core.start_audio_stream(sr1, a1, a2)
        self.video_thread = core.VideoThread("scr/hand_landmarker.task")
        self.video_thread.frame_ready.connect(self.update_frame)
        self.video_thread.start()

        self.session_sr = sr1
        self.stack.setCurrentIndex(1)
        self.showMaximized()
        self.session_active = True
        self.status_timer.start()
        self.encourage_timer.start()
        self.msg_idx = 0
        self.message_label.setText("👋  양손을 카메라에 보여주세요!")

    @QtCore.Slot(QtGui.QImage)
    def update_frame(self, qimg):
        self.video_label.setPixmap(QtGui.QPixmap.fromImage(qimg))
        now = time.time()
        if self.frame_tick is None:
            self.frame_tick = now
            self.frame_count = 0
        self.frame_count += 1
        elapsed = now - self.frame_tick
        if elapsed >= 1.0:
            self.fps = self.frame_count / elapsed
            self.frame_tick = now
            self.frame_count = 0

    def stop_control(self):
        if self.video_thread:
            self.video_thread.stop()
            self.video_thread = None
        core.stop_audio_stream()

        self.session_active = False
        self.status_timer.stop()
        self.encourage_timer.stop()
        self.stack.setCurrentIndex(0)
        self.showNormal()
        self.gauge_vol1.setValue(0.0)
        self.gauge_vol2.setValue(0.0)
        self.speed_label.setText("🐇   보통")
        self.frame_tick = None
        self.frame_count = 0
        self.fps = 0.0

    def refresh_status(self):
        if not self.session_active:
            return
        state = core.get_audio_state()
        self.gauge_vol1.setValue(state["volume1"])
        self.gauge_vol2.setValue(state["volume2"])
        avg = (state["speed1"] + state["speed2"]) / 2.0
        if avg < 0.8:
            self.speed_label.setText("🐢   천천히")
        elif avg < 1.2:
            self.speed_label.setText("🐇   보통")
        elif avg < 1.6:
            self.speed_label.setText("🏎️   빠르게")
        else:
            self.speed_label.setText("🚀   엄청 빨라!")

    # ---------- Theme ----------
    def apply_theme(self):
        self.setStyleSheet(
            """
            QMainWindow {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #FFE2EF, stop:0.5 #EADCFF, stop:1 #D6EEFF);
            }
            QWidget {
                font-family: -apple-system, "Apple SD Gothic Neo",
                    "Malgun Gothic", "Segoe UI", sans-serif;
                color: #2E2757;
            }
            QLabel#BigTitle {
                font-size: 42px;
                font-weight: 900;
                color: #5B3FFF;
                padding: 6px 0;
                letter-spacing: 1px;
            }
            QLabel#SubTitle {
                font-size: 22px;
                font-weight: 600;
                color: #6D5FBB;
                padding-bottom: 4px;
            }
            QLabel#StatusLabel {
                font-size: 22px;
                font-weight: 700;
                color: #4A3FAE;
                padding: 10px 18px;
                background: rgba(255,255,255,200);
                border-radius: 18px;
            }
            QLabel#PanelTitle {
                font-size: 22px;
                font-weight: 800;
                color: #5B3FFF;
                padding: 6px 4px 2px 4px;
            }
            QLabel#SpeedBig {
                font-size: 36px;
                font-weight: 900;
                color: #3A2F6B;
                padding: 22px;
                background: rgba(255,255,255,220);
                border-radius: 22px;
            }
            QLabel#EncourageLabel {
                font-size: 26px;
                font-weight: 800;
                color: #5B3FFF;
                padding: 16px 22px;
                background: rgba(255,255,255,225);
                border-radius: 20px;
            }
            QLabel#TipCard {
                font-size: 16px;
                font-weight: 600;
                color: #4A3FAE;
                padding: 16px 18px;
                background: rgba(255,255,255,210);
                border-radius: 18px;
                line-height: 1.6;
            }
            SongCard {
                background: rgba(255,255,255,230);
                border: 4px solid rgba(255,255,255,0);
                border-radius: 24px;
                font-size: 18px;
                font-weight: 700;
                color: #3A2F6B;
                padding: 14px;
            }
            SongCard:hover {
                border: 4px solid #B8A4FF;
                background: #FFFFFF;
            }
            SongCard[track="1"] {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #E3F0FF, stop:1 #BFD9FF);
                border: 4px solid #4A90E2;
                color: #15478B;
            }
            SongCard[track="2"] {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFE3EF, stop:1 #FFC2DA);
                border: 4px solid #F06292;
                color: #A3325C;
            }
            QPushButton#BtnStart {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFB067, stop:1 #FF5B9F);
                color: white;
                border: none;
                border-radius: 26px;
                padding: 18px 40px;
                font-size: 24px;
                font-weight: 900;
            }
            QPushButton#BtnStart:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FFC080, stop:1 #FF7BAF);
            }
            QPushButton#BtnStart:pressed {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #EE9555, stop:1 #EE4A8E);
            }
            QPushButton#BtnStart:disabled {
                background: #D6CFE8;
                color: #9990B8;
            }
            QPushButton#BtnRandom {
                background: white;
                color: #5B3FFF;
                border: 3px solid #B8A4FF;
                border-radius: 22px;
                padding: 14px 26px;
                font-size: 20px;
                font-weight: 800;
            }
            QPushButton#BtnRandom:hover {
                background: #F2ECFF;
            }
            QPushButton#BtnStop {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FF7B9F, stop:1 #FF4A7F);
                color: white;
                border: none;
                border-radius: 22px;
                padding: 14px 28px;
                font-size: 22px;
                font-weight: 900;
            }
            QPushButton#BtnStop:hover {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #FF8FAF, stop:1 #FF6B9A);
            }
            """
        )