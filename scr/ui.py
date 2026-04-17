"""
ConMusic UI Components - Design & Interface

This module contains all UI-related code:
- Custom gauge widgets (circular/linear)
- Main application window
- Theme styling
"""

import os
import wave
from PySide6 import QtCore, QtGui, QtWidgets

# Import core logic
import core


# --- Custom Widget: Circular Gauge ---
class CircularGauge(QtWidgets.QWidget):
    def __init__(self, title="", color="#4a7dff", max_value=2.0):
        super().__init__()
        self.title = title
        self.color = QtGui.QColor(color)
        self.max_value = max_value
        self.value = 0.0
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def setValue(self, value):
        self.value = max(0.0, min(value, self.max_value))
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)

        rect = self.rect()
        side = min(rect.width(), rect.height())
        painter.translate(rect.width() / 2, rect.height() / 2)

        # Background circle
        pen = QtGui.QPen(QtGui.QColor("#1f2332"), 8)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.drawEllipse(QtCore.QRectF(-side/2 + 20, -side/2 + 20, side - 40, side - 40))

        # Progress arc
        progress = (self.value / self.max_value) * 360
        pen = QtGui.QPen(self.color, 8)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QtCore.QRectF(-side/2 + 20, -side/2 + 20, side - 40, side - 40),
                       90 * 16, -int(progress * 16))

        # Center text
        painter.setPen(QtGui.QColor("#ffffff"))
        font = painter.font()
        font.setPointSize(20)
        font.setWeight(QtGui.QFont.Bold)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(-side/2, -15, side, 30),
                        QtCore.Qt.AlignCenter, f"{self.value:.2f}")

        # Title
        painter.setPen(QtGui.QColor("#b8bcc8"))
        font.setPointSize(10)
        font.setWeight(QtGui.QFont.Normal)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(-side/2, side/2 - 35, side, 20),
                        QtCore.Qt.AlignCenter, self.title)


# --- Custom Widget: Linear Gauge ---
class LinearGauge(QtWidgets.QWidget):
    def __init__(self, title="", min_value=0.5, max_value=2.0):
        super().__init__()
        self.title = title
        self.min_value = min_value
        self.max_value = max_value
        self.value = 1.0
        self.setMinimumHeight(80)
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Fixed)

    def setValue(self, value):
        self.value = max(self.min_value, min(value, self.max_value))
        self.update()

    def _getColor(self):
        # Color change by speed: slow(yellow) -> normal(green) -> fast(red)
        if self.value < 0.85:
            return QtGui.QColor("#ffa502")  # Yellow
        elif self.value < 1.15:
            return QtGui.QColor("#26de81")  # Green
        else:
            return QtGui.QColor("#ff6b6b")  # Red

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)

        rect = self.rect()
        margin = 10
        bar_height = 12
        bar_y = rect.height() - bar_height - margin - 20

        # Title
        painter.setPen(QtGui.QColor("#b8bcc8"))
        font = painter.font()
        font.setPointSize(10)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(margin, margin, rect.width() - 2*margin, 20),
                        QtCore.Qt.AlignLeft | QtCore.Qt.AlignVCenter, self.title)

        # Value display
        painter.setPen(QtGui.QColor("#ffffff"))
        font.setPointSize(14)
        font.setWeight(QtGui.QFont.Bold)
        painter.setFont(font)
        painter.drawText(QtCore.QRectF(margin, margin, rect.width() - 2*margin, 20),
                        QtCore.Qt.AlignRight | QtCore.Qt.AlignVCenter, f"{self.value:.2f}x")

        # Background bar
        bg_rect = QtCore.QRectF(margin, bar_y, rect.width() - 2*margin, bar_height)
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(QtGui.QColor("#1f2332"))
        painter.drawRoundedRect(bg_rect, bar_height/2, bar_height/2)

        # Progress bar
        progress = (self.value - self.min_value) / (self.max_value - self.min_value)
        progress_width = (rect.width() - 2*margin) * progress
        progress_rect = QtCore.QRectF(margin, bar_y, progress_width, bar_height)
        painter.setBrush(self._getColor())
        painter.drawRoundedRect(progress_rect, bar_height/2, bar_height/2)

        # Center (1.0x) marker
        center_x = margin + (rect.width() - 2*margin) * (1.0 - self.min_value) / (self.max_value - self.min_value)
        painter.setPen(QtGui.QPen(QtGui.QColor("#5a5f73"), 2))
        painter.drawLine(QtCore.QPointF(center_x, bar_y - 5),
                        QtCore.QPointF(center_x, bar_y + bar_height + 5))


# --- Main Window ---
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Dual Audio Control")
        self.setGeometry(100, 100, 800, 600)
        self.stack = QtWidgets.QStackedWidget()
        self.setCentralWidget(self.stack)

        # File selection screen
        page1 = QtWidgets.QWidget()
        lay1 = QtWidgets.QHBoxLayout(page1)
        lay1.setSpacing(32)
        lay1.setContentsMargins(40, 40, 40, 40)

        intro_card = QtWidgets.QFrame()
        intro_card.setObjectName("IntroCard")
        intro_layout = QtWidgets.QVBoxLayout(intro_card)
        intro_layout.setSpacing(16)
        intro_title = QtWidgets.QLabel("손 제스처 오디오 믹싱")
        intro_title.setObjectName("IntroTitle")
        intro_layout.addWidget(intro_title)

        subtitle = QtWidgets.QLabel("시작하기 전 준비 사항")
        subtitle.setStyleSheet("font-size: 15px; color: #e8eaed; margin-bottom: 8px;")
        intro_layout.addWidget(subtitle)

        steps = [
            "1. 조명이 균일한지 확인하고 카메라 위치를 고정합니다.",
            "2. 각 채널에 사용할 WAV 파일을 선택합니다 (동일 샘플레이트 권장).",
            "3. Start를 누른 뒤 손 엄지·검지 거리로 볼륨을, 양손 간 거리로 속도를 제어합니다.",
        ]
        for text in steps:
            lbl = QtWidgets.QLabel(text)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("margin-bottom: 8px; line-height: 1.8;")
            intro_layout.addWidget(lbl)

        intro_layout.addStretch(1)
        lay1.addWidget(intro_card, 1)

        file_card = QtWidgets.QFrame()
        file_card.setObjectName("FileCard")
        file_layout = QtWidgets.QVBoxLayout(file_card)
        file_layout.setSpacing(20)

        # File 1
        file1_label = QtWidgets.QLabel("오디오 트랙 1")
        file1_label.setStyleSheet("font-size: 13px; color: #b8bcc8; margin-bottom: 4px;")
        file_layout.addWidget(file1_label)

        self.edit1 = QtWidgets.QLineEdit()
        self.edit1.setPlaceholderText("첫 번째 WAV 파일 경로")
        self.btn1 = QtWidgets.QPushButton("파일 선택")
        row1 = QtWidgets.QHBoxLayout()
        row1.setSpacing(12)
        row1.addWidget(self.edit1, 1)
        row1.addWidget(self.btn1)
        file_layout.addLayout(row1)
        self.file1_info = QtWidgets.QLabel("선택된 파일 없음")
        self.file1_info.setStyleSheet("font-size: 12px; color: #5a5f73; margin-top: 4px;")
        file_layout.addWidget(self.file1_info)

        file_layout.addSpacing(16)

        # File 2
        file2_label = QtWidgets.QLabel("오디오 트랙 2")
        file2_label.setStyleSheet("font-size: 13px; color: #b8bcc8; margin-bottom: 4px;")
        file_layout.addWidget(file2_label)

        self.edit2 = QtWidgets.QLineEdit()
        self.edit2.setPlaceholderText("두 번째 WAV 파일 경로")
        self.btn2 = QtWidgets.QPushButton("파일 선택")
        row2 = QtWidgets.QHBoxLayout()
        row2.setSpacing(12)
        row2.addWidget(self.edit2, 1)
        row2.addWidget(self.btn2)
        file_layout.addLayout(row2)
        self.file2_info = QtWidgets.QLabel("선택된 파일 없음")
        self.file2_info.setStyleSheet("font-size: 12px; color: #5a5f73; margin-top: 4px;")
        file_layout.addWidget(self.file2_info)

        file_layout.addSpacing(24)

        self.btn_start = QtWidgets.QPushButton("Start")
        self.btn_start.setMinimumHeight(48)
        file_layout.addWidget(self.btn_start)
        file_layout.addStretch(1)

        lay1.addWidget(file_card, 1)
        self.stack.addWidget(page1)

        # Control screen
        page2 = QtWidgets.QWidget()
        lay2 = QtWidgets.QHBoxLayout(page2)
        lay2.setSpacing(24)
        lay2.setContentsMargins(24, 24, 24, 24)

        video_column = QtWidgets.QVBoxLayout()
        video_column.setSpacing(16)
        self.video_label = QtWidgets.QLabel()
        self.video_label.setScaledContents(True)
        self.video_label.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)
        self.video_label.setStyleSheet("border-radius: 12px; background: #12131f;")
        video_column.addWidget(self.video_label, 1)

        control_bar = QtWidgets.QHBoxLayout()
        control_bar.setSpacing(12)
        control_bar.addStretch(1)
        self.btn_stop = QtWidgets.QPushButton("Stop")
        self.btn_stop.setObjectName("btnStop")
        self.btn_stop.setMinimumWidth(120)
        self.btn_stop.setMinimumHeight(44)
        control_bar.addWidget(self.btn_stop)
        video_column.addLayout(control_bar)

        lay2.addLayout(video_column, 3)

        status_card = QtWidgets.QFrame()
        status_card.setObjectName("StatusCard")
        status_card.setMinimumWidth(400)
        status_layout = QtWidgets.QVBoxLayout(status_card)
        status_layout.setSpacing(20)

        title = QtWidgets.QLabel("세션 상태")
        title.setObjectName("StatusTitle")
        status_layout.addWidget(title)

        # Volume gauges
        vol_label = QtWidgets.QLabel("볼륨")
        vol_label.setStyleSheet("font-size: 12px; color: #b8bcc8; margin-top: 8px;")
        status_layout.addWidget(vol_label)

        vol_row = QtWidgets.QHBoxLayout()
        vol_row.setSpacing(20)
        self.gauge_vol1 = CircularGauge(title="왼쪽 (L)", color="#4a7dff", max_value=2.0)
        self.gauge_vol2 = CircularGauge(title="오른쪽 (R)", color="#a29bfe", max_value=2.0)
        vol_row.addWidget(self.gauge_vol1)
        vol_row.addWidget(self.gauge_vol2)
        status_layout.addLayout(vol_row)

        status_layout.addSpacing(8)

        # Speed gauges
        speed_label = QtWidgets.QLabel("재생 속도")
        speed_label.setStyleSheet("font-size: 12px; color: #b8bcc8; margin-top: 8px;")
        status_layout.addWidget(speed_label)

        self.gauge_speed1 = LinearGauge(title="왼쪽 트랙", min_value=0.5, max_value=2.0)
        self.gauge_speed2 = LinearGauge(title="오른쪽 트랙", min_value=0.5, max_value=2.0)
        status_layout.addWidget(self.gauge_speed1)
        status_layout.addWidget(self.gauge_speed2)

        status_layout.addSpacing(8)

        # System info
        info_label = QtWidgets.QLabel("시스템 정보")
        info_label.setStyleSheet("font-size: 12px; color: #b8bcc8; margin-top: 8px;")
        status_layout.addWidget(info_label)

        self.cam_status_label = QtWidgets.QLabel("카메라: 대기 중")
        self.session_sr_label = QtWidgets.QLabel("샘플레이트: -")
        self.system_message = QtWidgets.QLabel("Start 버튼으로 세션을 시작하세요.")
        self.system_message.setWordWrap(True)
        self.cam_status_label.setStyleSheet("font-size: 13px; margin-top: 6px;")
        self.session_sr_label.setStyleSheet("font-size: 13px; margin-top: 6px;")
        self.system_message.setStyleSheet("font-size: 13px; margin-top: 12px; padding: 16px; background: #0f1119; border-radius: 10px; line-height: 1.6;")

        for lbl in (self.cam_status_label, self.session_sr_label, self.system_message):
            status_layout.addWidget(lbl)

        status_layout.addStretch(1)
        lay2.addWidget(status_card, 1)
        self.stack.addWidget(page2)

        self.btn1.clicked.connect(self.select_file1)
        self.btn2.clicked.connect(self.select_file2)
        self.btn_start.clicked.connect(self.start_control)
        self.btn_stop.clicked.connect(self.stop_control)

        self.video_thread = None
        self.status_timer = QtCore.QTimer(self)
        self.status_timer.setInterval(400)
        self.status_timer.timeout.connect(self.refresh_status_panel)
        self.current_session_active = False
        self.session_sr = None
        self.frame_tick_start = None
        self.frame_counter = 0
        self.current_fps = 0.0
        self.apply_theme()

    def select_file1(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Select WAV 1", filter="WAV Files (*.wav)")
        if path:
            self.edit1.setText(path)
            self.file1_info.setText(self.describe_wav(path))

    def select_file2(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Select WAV 2", filter="WAV Files (*.wav)")
        if path:
            self.edit2.setText(path)
            self.file2_info.setText(self.describe_wav(path))

    def describe_wav(self, path):
        try:
            with wave.open(path, 'rb') as wf:
                sr = wf.getframerate()
                frames = wf.getnframes()
                channels = wf.getnchannels()
                duration = frames / float(sr) if sr else 0
            return f"{os.path.basename(path)} · {channels}ch · {sr}Hz · {duration:.1f}s"
        except FileNotFoundError:
            return "파일을 찾을 수 없습니다."
        except wave.Error:
            return "지원되지 않는 WAV 형식입니다."

    def start_control(self):
        f1, f2 = self.edit1.text(), self.edit2.text()
        if not f1 or not f2:
            QtWidgets.QMessageBox.warning(self, "Warning", "Both files must be selected")
            self.system_message.setText("두 개의 WAV 파일을 모두 선택하세요.")
            return
        sr1, a1 = core.load_mono(f1)
        sr2, a2 = core.load_mono(f2)
        if sr1 != sr2:
            QtWidgets.QMessageBox.critical(self, "Error", "Sample rates differ")
            self.system_message.setText("샘플레이트가 동일해야 합니다.")
            return

        core.start_audio_stream(sr1, a1, a2)
        self.video_thread = core.VideoThread("scr/hand_landmarker.task")
        self.video_thread.frame_ready.connect(self.update_frame)
        self.video_thread.start()

        # Fade animation
        self.fade_animation = QtCore.QPropertyAnimation(self.stack, b"windowOpacity")
        self.fade_animation.setDuration(300)
        self.fade_animation.setStartValue(1.0)
        self.fade_animation.setEndValue(0.0)
        self.fade_animation.setEasingCurve(QtCore.QEasingCurve.InOutQuad)
        self.fade_animation.finished.connect(lambda: self._complete_page_transition(1))
        self.fade_animation.start()

        self.session_sr = sr1
        self.session_sr_label.setText(f"샘플레이트: {sr1} Hz")
        self.system_message.setText("양손을 프레임 안에 두고 제스처를 시작하세요.")
        self.current_session_active = True
        self.status_timer.start()
        self.cam_status_label.setText("카메라: 초기화 중...")

    @QtCore.Slot(QtGui.QImage)
    def update_frame(self, qimg):
        import time
        pix = QtGui.QPixmap.fromImage(qimg)
        self.video_label.setPixmap(pix)
        now = time.time()
        if self.frame_tick_start is None:
            self.frame_tick_start = now
            self.frame_counter = 0
        self.frame_counter += 1
        elapsed = now - self.frame_tick_start
        if elapsed >= 1.0:
            self.current_fps = self.frame_counter / elapsed
            self.frame_tick_start = now
            self.frame_counter = 0

    def _complete_page_transition(self, page_index):
        """Complete page transition and fade in"""
        self.stack.setCurrentIndex(page_index)
        if page_index == 1:
            self.showMaximized()
        else:
            self.showNormal()

        # Fade in
        fade_in = QtCore.QPropertyAnimation(self.stack, b"windowOpacity")
        fade_in.setDuration(300)
        fade_in.setStartValue(0.0)
        fade_in.setEndValue(1.0)
        fade_in.setEasingCurve(QtCore.QEasingCurve.InOutQuad)
        fade_in.start()

    def stop_control(self):
        if self.video_thread:
            self.video_thread.stop()
            self.video_thread = None
        core.stop_audio_stream()

        # Fade animation
        self.fade_animation = QtCore.QPropertyAnimation(self.stack, b"windowOpacity")
        self.fade_animation.setDuration(300)
        self.fade_animation.setStartValue(1.0)
        self.fade_animation.setEndValue(0.0)
        self.fade_animation.setEasingCurve(QtCore.QEasingCurve.InOutQuad)
        self.fade_animation.finished.connect(lambda: self._complete_page_transition(0))
        self.fade_animation.start()

        self.current_session_active = False
        self.status_timer.stop()
        self.system_message.setText("세션이 종료되었습니다.")
        self.cam_status_label.setText("카메라: 대기 중")
        self.session_sr_label.setText("샘플레이트: -")

        # Reset gauges
        self.gauge_vol1.setValue(0.0)
        self.gauge_vol2.setValue(0.0)
        self.gauge_speed1.setValue(1.0)
        self.gauge_speed2.setValue(1.0)

        self.frame_tick_start = None
        self.frame_counter = 0
        self.current_fps = 0.0

    def refresh_status_panel(self):
        if not self.current_session_active:
            return

        # Use core module's getter function for thread-safe access
        state = core.get_audio_state()

        # Update gauges
        self.gauge_vol1.setValue(state['volume1'])
        self.gauge_vol2.setValue(state['volume2'])
        self.gauge_speed1.setValue(state['speed1'])
        self.gauge_speed2.setValue(state['speed2'])

        # Update system info
        self.cam_status_label.setText(f"카메라: {self.current_fps:.1f} FPS")
        if self.session_sr:
            self.session_sr_label.setText(f"샘플레이트: {self.session_sr} Hz")

    def apply_theme(self):
        self.setStyleSheet(
            """
            QMainWindow {
                background-color: #0a0b14;
                color: #e8eaed;
            }
            QWidget {
                background-color: transparent;
                color: #e8eaed;
                font-size: 14px;
                font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
            }
            QFrame#IntroCard, QFrame#FileCard, QFrame#StatusCard {
                background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 #161825, stop:1 #12131f);
                border: 1px solid #1f2332;
                border-radius: 16px;
                padding: 32px;
            }
            QLabel#IntroTitle, QLabel#StatusTitle {
                font-size: 24px;
                font-weight: 600;
                letter-spacing: -0.5px;
                margin-bottom: 16px;
                color: #ffffff;
            }
            QLabel {
                line-height: 1.6;
                color: #b8bcc8;
            }
            QLineEdit {
                border: 1px solid #252937;
                border-radius: 10px;
                padding: 12px 16px;
                background: #0f1119;
                selection-background-color: #4a7dff;
                color: #e8eaed;
                font-size: 14px;
            }
            QLineEdit:focus {
                border-color: #4a7dff;
                background: #12141d;
            }
            QLineEdit:hover {
                border-color: #2d3548;
            }
            QPushButton {
                border: none;
                border-radius: 10px;
                padding: 12px 24px;
                background-color: #4a7dff;
                color: #ffffff;
                font-weight: 600;
                font-size: 14px;
                letter-spacing: 0.3px;
            }
            QPushButton#btnStop {
                background-color: #ff4757;
            }
            QPushButton:hover {
                background-color: #5d8eff;
            }
            QPushButton#btnStop:hover {
                background-color: #ff6b7a;
            }
            QPushButton:pressed {
                background-color: #3d6ee6;
            }
            QPushButton#btnStop:pressed {
                background-color: #e63946;
            }
            QPushButton:disabled {
                background-color: #1f2332;
                color: #5a5f73;
            }
            """
        )
