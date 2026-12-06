"""
MainWindow: a three-page QStackedWidget.

  0  Picker  — choose mode (Rhythm / Free DJ), difficulty and songs
  1  Monitor — StageWidget (camera + game layer) and the HUD panel
  2  Result  — rank, stats, retry, sync calibration

Session lifecycle: start_control() → LoaderThread → _on_loaded() starts the
audio stream + VideoThread → finish_session() → _teardown().
"""

import glob
import os
import random
import time
import unicodedata

from PySide6 import QtCore, QtGui, QtWidgets

import audio
import chart
import game
from config import MUSIC_DIR, load_config, save_config_value
from loader import LEAD_IN_S, LoaderThread
from stage import StageWidget
from theme import CYAN, GOLD, PINK, PURPLE, fmt_time, stylesheet
from vision import VideoThread
from widgets import CircularGauge, SongCard

PAGE_PICKER, PAGE_MONITOR, PAGE_RESULT = 0, 1, 2

SONG_EMOJIS = ["🎵", "🎶", "🎧", "🎤", "🎹", "🥁", "🎸", "🎺", "🎷", "📀"]
COMBO_MILESTONES = (10, 25, 50, 100, 150, 200)
SYNC_NUDGE_MS = 10

ENCOURAGE_MESSAGES = [
    "손가락을 쫙 펴보세요!",
    "양손을 멀리 벌리면 엄청 빨라져요!",
    "우와, 멋진 디제잉이에요!",
    "두 음악이 완벽하게 섞이고 있어요!",
    "손에서 마법 불빛이 나와요!",
    "엄지와 검지 간격을 조절해보세요!",
]

RHYTHM_TIPS = (
    "💡 팁\n"
    "• 파란 블록 = 왼손, 빨간 블록 = 오른손\n"
    "• 원이 블록에 딱 닿을 때 콕!\n"
    "• 화살표 블록은 그 방향으로 슥 베기\n"
    "• 미스하면 음악이 먹먹해져요\n"
    "• ← → 키: 싱크 조정 · ESC: 그만하기"
)
DJ_TIPS = (
    "💡 팁\n"
    "• 엄지와 검지로 볼륨 조절\n"
    "• 양손을 벌려서 속도 조절\n"
    "• 미션 자세를 잠깐 유지하면 성공!"
)


def list_songs():
    """Songs in music/ (WAV/MP3/...). Files named "Artist - Title" win if there are any."""
    songs = sorted(
        f for f in glob.glob(os.path.join(MUSIC_DIR, "*"))
        if f.lower().endswith(audio.SONG_EXTENSIONS)
    )
    named = [s for s in songs if " - " in os.path.basename(s)]
    return named or songs


def _song_key(name):
    """Comparable song name: macOS stores "ñ" decomposed (NFD), Windows composed (NFC)."""
    return unicodedata.normalize("NFC", name).strip().casefold()


def dj_mood_message(v1, v2, speed):
    """Live feedback line under the DJ speed readout."""
    if v1 < 0.2 and v2 < 0.2:
        return "볼륨을 높여요! 🔈"
    if v1 > 1.8 and v2 > 1.8:
        if speed > 1.5:
            return "🔥 폭주 모드! MAX 스피드! 🔥"
        if speed < 0.8:
            return "💥 엄청난 묵직함! 더블 베이스!"
        return "🔊 환상의 풀 사운드 콤보!"
    if v1 > 1.5 and v2 < 0.5:
        return "🎛️ [왼손] 단독 스크래치!"
    if v2 > 1.5 and v1 < 0.5:
        return "🎛️ [오른손] 파워 터치!"
    if speed < 0.8:
        return "🐢 느긋한 템포루프~"
    if speed < 1.3:
        return "🎶 완벽하게 매끄러운 믹싱!"
    if speed < 1.6:
        return "🚀 템포 상승 중! 달려요!"
    return "⚡ 빛의 속도! OVERDRIVE!"


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("손으로 연주해요!")
        self.setGeometry(100, 100, 1200, 800)

        self.stack = QtWidgets.QStackedWidget()
        self.setCentralWidget(self.stack)

        cfg = load_config()
        self.dj_stage_seconds = float(cfg["dj_stage_seconds"])
        self.rhythm_stage_seconds = float(cfg["rhythm_stage_seconds"])
        self.input_offset_ms = int(cfg["input_offset_ms"])
        self.difficulty_songs = cfg["difficulty_songs"] if isinstance(cfg["difficulty_songs"], dict) else {}

        # Picker state
        self.mode = "rhythm"
        self.difficulty = "easy"
        self.selected = [None, None]  # SongCard per track slot

        # Session state
        self.video_thread = None
        self.loader = None
        self.session_active = False
        self.session_job = None
        self.session_start = 0.0
        self.rhythm = None
        self.missions = game.MissionManager()
        self._rhythm_started = False
        self._calib_target = None
        self.msg_idx = 0

        self.status_timer = QtCore.QTimer(self)      # HUD, 10Hz
        self.status_timer.setInterval(100)
        self.status_timer.timeout.connect(self.refresh_status)

        self.frame_timer = QtCore.QTimer(self)       # rhythm judge + repaint, ~60fps
        self.frame_timer.setTimerType(QtCore.Qt.PreciseTimer)
        self.frame_timer.setInterval(16)
        self.frame_timer.timeout.connect(self._rhythm_tick)

        self.encourage_timer = QtCore.QTimer(self)   # DJ tip rotation
        self.encourage_timer.setInterval(3500)
        self.encourage_timer.timeout.connect(self._rotate_message)

        self._build_picker_page()
        self._build_monitor_page()
        self._build_result_page()
        self.setStyleSheet(stylesheet())
        self._set_mode("rhythm")

        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Escape), self, self._on_escape)
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Left), self,
                        lambda: self._nudge_offset(-SYNC_NUDGE_MS))
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key_Right), self,
                        lambda: self._nudge_offset(SYNC_NUDGE_MS))

    def closeEvent(self, event):
        self._teardown()
        if self.loader is not None:
            self.loader.wait(5000)
        event.accept()

    # ------------------------------------------------------------------
    # Page 0: picker
    # ------------------------------------------------------------------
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
        for key, cfg in chart.DIFFICULTIES.items():
            b = QtWidgets.QPushButton(cfg["label"])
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

        # Song grid (cards are placed by _layout_cards, which hides songs the
        # current difficulty doesn't offer)
        # inside a scroll area so any number of songs fits without squashing cards.
        grid_host = QtWidgets.QWidget()
        grid_host.setObjectName("SongGrid")
        self.song_grid = QtWidgets.QGridLayout(grid_host)
        self.song_grid.setSpacing(16)
        self.song_grid.setContentsMargins(0, 0, 6, 0)  # room for the scrollbar
        for col in range(3):
            self.song_grid.setColumnStretch(col, 1)  # equal columns, whatever the name length
        self.song_cards = []
        for i, path in enumerate(list_songs()):
            card = SongCard(path, SONG_EMOJIS[i % len(SONG_EMOJIS)])
            card.clicked.connect(lambda _=False, c=card: self._on_card_clicked(c))
            self.song_cards.append(card)
        scroll = QtWidgets.QScrollArea()
        scroll.setObjectName("SongScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(grid_host)
        self.song_scroll = scroll
        lay.addWidget(scroll, 1)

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
        """Songs required by the current mode."""
        return 1 if self.mode == "rhythm" else 2

    def _selected_count(self):
        return sum(1 for s in self.selected if s is not None)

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
        self._refresh_cards()

    def _available_cards(self):
        """Cards offered right now: per-difficulty list in Rhythm mode, all in DJ mode."""
        if self.mode != "rhythm":
            return list(self.song_cards)
        names = self.difficulty_songs.get(self.difficulty) or []
        wanted = {_song_key(n) for n in names}
        cards = [c for c in self.song_cards if _song_key(c.name) in wanted]
        return cards or list(self.song_cards)  # nothing configured/matched: show all

    def _layout_cards(self):
        """Re-fill the grid with only the available cards, packed from the top-left."""
        available = self._available_cards()
        for c in self.song_cards:
            self.song_grid.removeWidget(c)
            c.setVisible(c in available)
        cols = 3
        for i, c in enumerate(available):
            self.song_grid.addWidget(c, i // cols, i % cols)
        self.song_scroll.verticalScrollBar().setValue(0)
        # A song that just got hidden can't stay selected.
        for i, s in enumerate(self.selected):
            if s is not None and s not in available:
                s.track = 0
                self.selected[i] = None

    def _refresh_cards(self):
        self._layout_cards()
        for c in self.song_cards:
            c.refresh(rhythm=self.mode == "rhythm")
        self._refresh_picker_status()

    def _on_card_clicked(self, card):
        if self.mode == "rhythm":
            # Single selection, click again to deselect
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
            # Both slots full: drop track 1, shift track 2 up, new card becomes track 2
            self.selected[0].track = 0
            self.selected = [self.selected[1], card]
            self.selected[0].track = 1
            card.track = 2
        self._refresh_cards()

    def _pick_random(self):
        for c in self.song_cards:
            c.track = 0
        self.selected = [None, None]
        need = self._needed()
        available = self._available_cards()
        if len(available) >= need:
            for i, c in enumerate(random.sample(available, need)):
                c.track = i + 1
                self.selected[i] = c
        self._refresh_cards()

    def _refresh_picker_status(self):
        n, need = self._selected_count(), self._needed()
        if n >= need:
            self.status_label.setText("준비 완료! 시작 버튼을 누르세요.")
        else:
            self.status_label.setText(f"🎼  {n} / {need}  골랐어요")
        self.btn_start.setEnabled(n >= need and self.loader is None)

    # ------------------------------------------------------------------
    # Page 1: monitor
    # ------------------------------------------------------------------
    def _build_monitor_page(self):
        page = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(page)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(18)

        # Left: title + stage + message + stop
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
            diff = chart.DIFFICULTIES[self.session_job["difficulty"]]["label"]
            self.banner_label.setText(f"🎵 리듬 스테이지 · {diff}")
            self.gauge_title.setText("믹스 상태")
            self.gauge_vol1.configure("그루브", PURPLE, 1.0)
            self.gauge_vol2.configure("정확도", GOLD, 1.0)
            self.speed_title.setText("판정")
            self.tip_label.setText(RHYTHM_TIPS)
            self.message_label.setText("카운트다운이 끝나면 시작해요!")
        else:
            self.banner_label.setText("🔥 라이브 믹싱 중")
            self.gauge_title.setText("볼륨 다이얼")
            self.gauge_vol1.configure("트랙 1", CYAN, 2.0)
            self.gauge_vol2.configure("트랙 2", PINK, 2.0)
            self.speed_title.setText("재생 속도")
            self.tip_label.setText(DJ_TIPS)
            self.message_label.setText("게임 시작! 양손을 카메라에 보여주세요!")
        self.mission_label.setText("")
        self.mission_label.setStyleSheet("")
        self.score_label.setText("SCORE: 0")
        self.combo_label.setText("COMBO: 0x")
        self.speed_label.setText("")

    def _rotate_message(self):
        self.msg_idx = (self.msg_idx + 1) % len(ENCOURAGE_MESSAGES)
        self.message_label.setText(ENCOURAGE_MESSAGES[self.msg_idx])

    # ------------------------------------------------------------------
    # Page 2: result
    # ------------------------------------------------------------------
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

    def _show_rhythm_result(self, completed):
        g = self.rhythm
        acc = g.final_accuracy() if completed else g.accuracy()
        letter, name = game.rank_for(acc)
        if completed:
            full_combo = g.counts["miss"] == 0 and g.total > 0
            self.result_rank_label.setText(
                f"{letter}  ·  {name}" + ("\n✨ FULL COMBO ✨" if full_combo else "")
            )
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
        # Offer auto-calibration when the player was consistently early/late
        if len(g.errors) >= 10 and abs(med_ms) >= 20:
            self._calib_target = int(round(self.input_offset_ms + med_ms))
            self.btn_calib.setText(
                f"🎯 싱크 자동 보정 적용 ({self.input_offset_ms:+d}ms → {self._calib_target:+d}ms)"
            )
            self.btn_calib.show()

    def _show_dj_result(self, completed):
        m = self.missions
        ratio = m.success_ratio()
        letter, name = game.rank_for(ratio)
        self.result_rank_label.setText(
            f"{letter}  ·  {name}" if completed else "끝까지 플레이하면 랭크가 나와요! 🎛️"
        )
        self.result_score_label.setText(f"점수 {m.score:,}")
        self.result_detail_label.setText(
            f"미션 성공 {m.success} / {m.total}  ({ratio * 100:.0f}%)   ·   최대 콤보 {m.max_combo}"
        )

    def _apply_calibration(self):
        if self._calib_target is None:
            return
        self.input_offset_ms = self._calib_target
        save_config_value("input_offset_ms", self.input_offset_ms)
        self.btn_calib.setText(f"✅ 싱크 보정 저장됨 ({self.input_offset_ms:+d}ms)")

    def go_home(self):
        self.stack.setCurrentIndex(PAGE_PICKER)
        self.showNormal()
        self._refresh_picker_status()

    def retry(self):
        if self.session_job:
            self._start_job(dict(self.session_job))

    # ------------------------------------------------------------------
    # Session control
    # ------------------------------------------------------------------
    def start_control(self):
        need = self._needed()
        if self._selected_count() < need or self.loader is not None:
            return
        self._start_job({
            "mode": self.mode,
            "difficulty": self.difficulty,
            "paths": [s.path for s in self.selected[:need]],
            "names": [s.name for s in self.selected[:need]],
            "stage_seconds": self.rhythm_stage_seconds,
        })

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
        self.stack.setCurrentIndex(PAGE_PICKER)

    def _start_audio(self, data):
        """Open the audio stream for this session. Returns False (after telling the user) on failure."""
        try:
            if data["mode"] == "rhythm":
                audio.set_mix(1.0, 0.0)
                audio.start_rhythm_stream(
                    data["sr"], data["clean"], data["muffled"],
                    lead_in=LEAD_IN_S, stop_at=data["stage_end"],
                )
            else:
                audio.reset_mix()
                audio.start_dj_stream(data["sr"], data["a1"], data["a2"])
            return True
        except Exception as e:
            QtWidgets.QMessageBox.warning(
                self,
                "오디오 오류",
                "오디오 출력 장치를 열 수 없습니다.\n"
                f"시스템 오디오 설정을 확인한 뒤 다시 시도해주세요.\n\n({e})",
            )
            self.stack.setCurrentIndex(PAGE_PICKER)
            return False

    def _on_loaded(self, data):
        if not self._start_audio(data):
            return

        mode = data["mode"]
        self._configure_monitor(mode)
        self.video_thread = VideoThread(mode=mode)
        self.video_thread.frame_ready.connect(self.stage.set_frame)

        if mode == "rhythm":
            cfg = chart.DIFFICULTIES[data["difficulty"]]
            self.rhythm = game.RhythmGame(data["notes"], cfg)
            beats = [b for b in data["analysis"]["beats"] if b <= data["stage_end"]]
            self.stage.reset("rhythm", self.rhythm, beats, data["stage_end"])
            self.video_thread.hands_ready.connect(self._on_hands)
            self._rhythm_started = False
            self.frame_timer.start()
            audio.play_sfx("start")
        else:
            self.rhythm = None
            self.missions.reset()
            self.stage.reset("dj")
            self.msg_idx = 0
            self.encourage_timer.start()

        self.video_thread.start()
        self.session_active = True
        self.session_start = time.monotonic()
        self.status_timer.start()
        self.stack.setCurrentIndex(PAGE_MONITOR)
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
        audio.stop_stream()

    def _on_escape(self):
        if self.session_active:
            self.finish_session(completed=False)

    def finish_session(self, completed):
        if not self.session_active:
            return
        self._teardown()

        self.btn_calib.hide()
        self.result_title.setText("🔥 스테이지 클리어 🔥" if completed else "⏸ 스테이지 중단")
        if self.session_job["mode"] == "rhythm":
            self._show_rhythm_result(completed)
        else:
            self._show_dj_result(completed)

        self.stack.setCurrentIndex(PAGE_RESULT)
        self.gauge_vol1.setValue(0.0)
        self.gauge_vol2.setValue(0.0)

    def _nudge_offset(self, delta):
        if not self.session_active or self.session_job["mode"] != "rhythm":
            return
        self.input_offset_ms += delta
        save_config_value("input_offset_ms", self.input_offset_ms)
        self.message_label.setText(
            f"🎚️ 싱크 {self.input_offset_ms:+d}ms (판정이 늦으면 →, 이르면 ←)"
        )

    # ------------------------------------------------------------------
    # Rhythm loop
    # ------------------------------------------------------------------
    def _judge_time(self, t_mono):
        """Song time a hand sample taken at `t_mono` is judged against."""
        return audio.song_time_at(t_mono) - self.input_offset_ms / 1000.0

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
            audio.play_sfx("combo")
            self.stage.show_banner(f"{combo} COMBO!")
        else:
            audio.play_sfx("perfect" if judge == "perfect" else "hit")

    def _rhythm_tick(self):
        if not self.session_active or self.rhythm is None:
            return
        for ev in self.rhythm.update(self._judge_time(time.monotonic())):
            self._on_judge(ev)
        if not self._rhythm_started and audio.song_time() >= 0:
            self._rhythm_started = True
            self.message_label.setText("🎵 박자에 맞춰 블록을 콕! 미스하면 음악이 먹먹해져요")
        # Groove drives the clean ↔ muffled mix
        gv = min(1.0, self.rhythm.groove / 0.8)
        audio.set_mix(0.25 + 0.75 * gv, 1.0 - gv)
        self.stage.update()

    # ------------------------------------------------------------------
    # HUD refresh (10Hz)
    # ------------------------------------------------------------------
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
        self.mission_label.setText(
            f"⏱ {fmt_time(audio.song_time())} / {fmt_time(self.stage.stage_end)}"
            f"   ·   노트 {g.judged} / {g.total}"
        )
        if audio.is_song_finished():
            self.finish_session(completed=True)

    def _refresh_dj_hud(self):
        now = time.monotonic()
        mix = audio.get_mix()
        v1, v2, speed = mix["volume1"], mix["volume2"], mix["speed"]
        self.stage.hands_count = mix["hands"]

        self.gauge_vol1.setValue(v1)
        self.gauge_vol2.setValue(v2)
        self.speed_label.setText(f"{speed:.2f}x\n{dj_mood_message(v1, v2, speed)}")

        m = self.missions
        ev = m.update(now, (v1, v2, speed), hands_ok=mix["hands"] == 2)
        if ev:
            self._on_mission_event(ev)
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

    def _on_mission_event(self, ev):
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
            if self.video_thread:
                self.video_thread.trigger_perfect_effect()
            audio.play_sfx("combo" if self.missions.combo in COMBO_MILESTONES else "perfect")
        elif ev["type"] == "fail":
            self.mission_label.setText(
                "💦 시간 초과! 콤보 초기화!" if ev["combo_lost"] else "💦 시간 초과! 다음 미션으로!"
            )
            self.mission_label.setStyleSheet("")
