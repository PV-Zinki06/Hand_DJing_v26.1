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
SONG_EMOJIS = ["", "", "", "", "", "", "", "", "", ""]

ENCOURAGE_MESSAGES = [
    "손가락을 쫙 펴보세요!",
    "양손을 멀리 벌리면 엄청 빨라져요!",
    "우와, 멋진 디제잉이에요!",
    "두 음악이 완벽하게 섞이고 있어요!",
    "손에서 마법 불빛이 나와요!",
    "엄지와 검지 간격을 조절해보세요!",
]


# --- Cute circular volume gauge (emoji face inside) ---
class CircularGauge(QtWidgets.QWidget):
    def __init__(self, emoji="", title="", color="#00E5FF", max_value=2.0):
        super().__init__()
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
        progress = self.value / self.max_value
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
        font = painter.font()
        font.setFamily("Courier New")
        font.setPointSize(max(10, int(r * 0.45)))
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(
            QtCore.QRectF(cx - r, cy - r, 2 * r, 2 * r),
            QtCore.Qt.AlignCenter,
            f"{pct}%",
        )

        # Title
        painter.setPen(QtGui.QColor("#8C9BAB"))
        font.setFamily("-apple-system")
        font.setPointSize(14)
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
            badge = " [CH 1]"
        elif self.track == 2:
            badge = " [CH 2]"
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

        # Gaming State
        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.current_mission = None
        self.mission_start = 0

        self.status_timer = QtCore.QTimer(self)
        self.status_timer.setInterval(250)
        self.status_timer.timeout.connect(self.refresh_status)

        self.encourage_timer = QtCore.QTimer(self)
        self.encourage_timer.setInterval(3500)
        self.encourage_timer.timeout.connect(self._rotate_message)

        self._build_picker_page()
        self._build_monitor_page()
        self._build_result_page()
        self.apply_theme()


    def closeEvent(self, event):
        self.stop_control()
        event.accept()

    # ---------- Page 1: Song picker ----------
    def _build_picker_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(40, 32, 40, 32)
        lay.setSpacing(18)

        title = QtWidgets.QLabel("🚀 우주 DJ 마스터")
        title.setObjectName("BigTitle")
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)

        subtitle = QtWidgets.QLabel("신나는 음악 두 곡을 골라봐요!")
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
        self.status_label = QtWidgets.QLabel("🎧 0 / 2 준비됨")
        self.status_label.setObjectName("StatusLabel")
        bottom.addWidget(self.status_label, 1)

        self.btn_random = QtWidgets.QPushButton("랜덤 뽑기")
        self.btn_random.setObjectName("BtnRandom")
        self.btn_random.clicked.connect(self._pick_random)
        bottom.addWidget(self.btn_random)

        self.btn_start = QtWidgets.QPushButton("디제잉 시작!")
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
            self.status_label.setText("준비 완료! 시작 버튼을 누르세요.")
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

        banner = QtWidgets.QLabel("🔥 라이브 믹싱 중")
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
        self.message_label = QtWidgets.QLabel("카메라에 양손을 보여주세요!")
        self.message_label.setObjectName("EncourageLabel")
        bottom.addWidget(self.message_label, 1)

        self.btn_stop = QtWidgets.QPushButton("안전하게 끄기")
        self.btn_stop.setObjectName("BtnStop")
        self.btn_stop.clicked.connect(self.stop_control)
        bottom.addWidget(self.btn_stop)
        left.addLayout(bottom)

        lay.addLayout(left, 3)

        # Right: gauges
        right = QtWidgets.QVBoxLayout()
        right.setSpacing(16)

        # 게임 피드백 영역
        score_row = QtWidgets.QHBoxLayout()
        self.score_label = QtWidgets.QLabel("SCORE: 0")
        self.score_label.setObjectName("ScoreLabel")
        self.combo_label = QtWidgets.QLabel("COMBO: 0x")
        self.combo_label.setObjectName("ComboLabel")
        score_row.addWidget(self.score_label)
        score_row.addWidget(self.combo_label)
        right.addLayout(score_row)

        self.mission_label = QtWidgets.QLabel("🎯 미션을 기다리는 중...")
        self.mission_label.setObjectName("MissionLabel")
        self.mission_label.setWordWrap(True)
        self.mission_label.setAlignment(QtCore.Qt.AlignCenter)
        right.addWidget(self.mission_label)

        vol_title = QtWidgets.QLabel("볼륨 다이얼")
        vol_title.setObjectName("PanelTitle")
        right.addWidget(vol_title)

        vol_row = QtWidgets.QHBoxLayout()
        vol_row.setSpacing(12)
        self.gauge_vol1 = CircularGauge(
            title="트랙 1", color="#00E5FF", max_value=2.0
        )
        self.gauge_vol2 = CircularGauge(
            title="트랙 2", color="#FF2A6D", max_value=2.0
        )
        vol_row.addWidget(self.gauge_vol1)
        vol_row.addWidget(self.gauge_vol2)
        right.addLayout(vol_row)

        speed_title = QtWidgets.QLabel("재생 속도")
        speed_title.setObjectName("PanelTitle")
        right.addWidget(speed_title)

        self.speed_label = QtWidgets.QLabel("보통")
        self.speed_label.setObjectName("SpeedBig")
        self.speed_label.setAlignment(QtCore.Qt.AlignCenter)
        right.addWidget(self.speed_label)

        tip = QtWidgets.QLabel(
            "💡 팁\n"
            "• 엄지와 검지로 볼륨 조절\n"
            "• 양손을 벌려서 속도 조절"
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


    # ---------- Page 3: Result ----------
    def _build_result_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(40, 60, 40, 60)
        lay.setSpacing(20)

        title = QtWidgets.QLabel("🔥 스테이지 클리어 🔥")
        title.setObjectName("BigTitle")
        title.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(title)

        self.result_score_label = QtWidgets.QLabel("최종 점수: 0")
        self.result_score_label.setObjectName("ResultScore")
        self.result_score_label.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.result_score_label)

        self.result_rank_label = QtWidgets.QLabel("오늘의 랭크: 새싹 DJ 🌱")
        self.result_rank_label.setObjectName("ResultRank")
        self.result_rank_label.setAlignment(QtCore.Qt.AlignCenter)
        lay.addWidget(self.result_rank_label)

        lay.addStretch(1)

        btn_restart = QtWidgets.QPushButton("메인 메뉴로")
        btn_restart.setObjectName("BtnRestart")
        btn_restart.clicked.connect(self.go_home)
        lay.addWidget(btn_restart, 0, QtCore.Qt.AlignHCenter)

        self.stack.addWidget(page)

    def go_home(self):
        self.stack.setCurrentIndex(0)
        self.showNormal()
        self._pick_random() # reset selection

    # ---------- Game Logic ----------
    def _pick_new_mission(self):
        import random
        missions = [
            {"msg": "🎯 콤보: 양손 볼륨을 최대로!!!", "type": "max_all"},
            {"msg": "🎯 콤보: 빛의 속도로 양손을 벌려라!", "type": "fast_speed"},
            {"msg": "🎯 콤보: 거북이처럼 천천히 좁혀라!", "type": "slow_speed"},
            {"msg": "🎯 콤보: [왼손]만 크게 볼륨 UP!", "type": "left_only"},
            {"msg": "🎯 콤보: [오른손]만 크게 볼륨 UP!", "type": "right_only"}
        ]
        self.current_mission = random.choice(missions)
        self.mission_start = time.time()
        self.mission_label.setText(self.current_mission["msg"])
        self.mission_label.setStyleSheet("color: #00E5FF; border: 2px solid #00E5FF; background: rgba(0,229,255,0.1); padding: 14px; border-radius: 12px;")

    def _check_mission(self, v1, v2, avg):
        if not self.current_mission: return False
        t = self.current_mission["type"]
        success = False
        if t == "max_all" and v1 > 1.8 and v2 > 1.8: success = True
        elif t == "fast_speed" and avg > 1.6: success = True
        elif t == "slow_speed" and avg < 0.8: success = True
        elif t == "left_only" and v1 > 1.6 and v2 < 0.5: success = True
        elif t == "right_only" and v2 > 1.6 and v1 < 0.5: success = True
        return success

    def _update_score_ui(self):
        self.score_label.setText(f"SCORE: {self.score}")
        self.combo_label.setText(f"COMBO: {self.combo}x")
        if self.combo > self.max_combo:
            self.max_combo = self.combo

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

        try:
            core.start_audio_stream(sr1, a1, a2)
        except Exception as e:
            QtWidgets.QMessageBox.warning(
                self,
                "오디오 오류",
                "오디오 출력 장치를 열 수 없습니다.\n"
                f"시스템 오디오 설정을 확인한 뒤 다시 시도해주세요.\n\n({e})",
            )
            return
        self.video_thread = core.VideoThread("scr/hand_landmarker.task")
        self.video_thread.frame_ready.connect(self.update_frame)
        self.video_thread.start()

        self.session_sr = sr1
        self.score = 0
        self.combo = 0
        self.max_combo = 0
        self.current_mission = None
        self._update_score_ui()
        self.stack.setCurrentIndex(1)
        self.showMaximized()
        self.session_active = True
        self.status_timer.start()
        self.encourage_timer.start()
        self.msg_idx = 0
        self.message_label.setText("게임 시작! 양손을 카메라에 보여주세요!")

    @QtCore.Slot(QtGui.QImage)
    def update_frame(self, qimg):
        state = core.get_audio_state()
        if not state.get("valid", True):
            painter = QtGui.QPainter(qimg)
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            
            w, h = qimg.width(), qimg.height()
            panel_w, panel_h = 440, 100
            px, py = (w - panel_w) // 2, (h - panel_h) // 2
            
            font = painter.font()
            font.setPointSize(28)
            font.setBold(True)
            painter.setFont(font)
            
            painter.setPen(QtGui.QColor(255, 42, 109))
            painter.drawText(QtCore.QRectF(px, py-10, panel_w, panel_h), QtCore.Qt.AlignCenter, "손 인식이 안됨")
            
            font.setPointSize(18)
            painter.setFont(font)
            painter.setPen(QtGui.QColor(0, 229, 255))
            painter.drawText(QtCore.QRectF(px, py+35, panel_w, panel_h), QtCore.Qt.AlignCenter, "두 손을 화면에 다시 보여주세요!")
            
            painter.end()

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
        
        # 랭크 계산
        rank = "새싹 DJ 🌱"
        if self.score > 5000: rank = "전설의 우주 믹스 마스터 👑"
        elif self.score > 2000: rank = "블랙홀 폭발 DJ 🚀"
        elif self.score > 500: rank = "반짝반짝 은하계 DJ ✨"
        
        self.result_score_label.setText(f"최종 점수: {self.score} 점\n(최대 콤보: {self.max_combo} 번)")
        self.result_rank_label.setText(f"오늘의 랭크:\n{rank}")
        
        self.stack.setCurrentIndex(2)
        
        self.gauge_vol1.setValue(0.0)
        self.gauge_vol2.setValue(0.0)
        self.speed_label.setText("보통")
        self.frame_tick = None
        self.frame_count = 0
        self.fps = 0.0

    def refresh_status(self):
        if not self.session_active:
            return
        state = core.get_audio_state()
        v1 = state["volume1"]
        v2 = state["volume2"]
        avg = (state["speed1"] + state["speed2"]) / 2.0
        
        self.gauge_vol1.setValue(v1)
        self.gauge_vol2.setValue(v2)

        # 다이나믹 게임 형식 콤보 피드백 생성
        msg = ""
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
        self.speed_label.setText(msg)

        # 게임 미션 로직
        import time
        if self.current_mission is None:
            self._pick_new_mission()
        else:
            elapsed = time.time() - self.mission_start
            if self._check_mission(v1, v2, avg):
                self.score += 100 + (self.combo * 20)
                self.combo += 1
                self._update_score_ui()
                self.mission_label.setText("✨ PERFECT! 미션 성공! ✨")
                self.mission_label.setStyleSheet("color: #FFFFFF; font-weight: 900; background: #FF2A6D; padding: 14px; border-radius: 12px; font-size: 20px;")
                self.current_mission = {"type": "WAITING"}
                
                # Core 이벤트 트리거
                try:
                    core.trigger_perfect_effect()
                except: pass
                
                QtCore.QTimer.singleShot(2500, self._pick_new_mission)
            elif elapsed > 10.0:
                # 미션 실패/시간초과
                if self.combo > 0:
                    self.mission_label.setText("💦 10초 초과! 미션 실패... 콤보 초기화!")
                    self.combo = 0
                    self._update_score_ui()
                else:
                    self.mission_label.setText("💦 10초 초과! 미션 실패...")
                self.current_mission = {"type": "WAITING"}
                QtCore.QTimer.singleShot(2500, self._pick_new_mission)
        


    # ---------- Theme ----------
    def apply_theme(self):
        self.setStyleSheet(
            """
            QMainWindow {
                background: #0B0F19;
                border-image: url('assets/bg_space.svg') 0 0 0 0 stretch stretch;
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
                text-align: center;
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
                font-size: 36px;
                font-weight: 900;
                color: #00E5FF;
            }
            QLabel#ResultRank {
                font-size: 42px;
                font-weight: 900;
                color: #FF2A6D;
                background: rgba(255, 42, 109, 0.1);
                padding: 30px;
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
            QLabel#SpeedBig {
                font-size: 26px;
                font-weight: 900;
                color: #FF2A6D;
                padding: 22px;
                background: rgba(255, 42, 109, 0.1);
                border: 1px solid rgba(255, 42, 109, 0.3);
                border-radius: 16px;
                letter-spacing: 2px;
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
                line-height: 1.8;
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
            """
        )