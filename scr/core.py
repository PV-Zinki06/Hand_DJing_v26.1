"""
ConMusic Core Engine - Audio & Video Processing Logic

This module handles all core functionality:
- Audio loading, streaming, and mixing
- Hand gesture detection and tracking
- Gesture-to-parameter mapping (volume/speed control)
"""

import threading
import time
import numpy as np
import sounddevice as sd
import scipy.io.wavfile as wav
import cv2
import mediapipe as mp
from PySide6 import QtCore, QtGui

# --- Global State Variables ---
current_speed1 = current_speed2 = 1.0
current_volume1 = current_volume2 = 1.0
smoothed_speed1 = smoothed_speed2 = 1.0
smoothed_volume1 = smoothed_volume2 = 1.0
alpha_speed = 0.1
alpha_volume = 0.6
playback_pos_f1 = playback_pos_f2 = 0.0
lock = threading.Lock()
audio_stream = None


# --- Audio Processing Functions ---
def load_mono(path):
    """Load WAV file and convert to mono float32 normalized to [-1, 1]"""
    sr, data = wav.read(path)
    data = data.astype(np.float32) / np.iinfo(data.dtype).max
    if data.ndim > 1:
        data = data.mean(axis=1, keepdims=True)
    else:
        data = data.reshape(-1, 1)
    return sr, data


def start_audio_stream(sr, audio1, audio2):
    """Start real-time audio streaming with variable speed/volume mixing"""
    global audio_stream, playback_pos_f1, playback_pos_f2
    playback_pos_f1 = playback_pos_f2 = 0.0

    def callback(outdata, frames, time_info, status):
        global playback_pos_f1, playback_pos_f2
        with lock:
            s1 = max(current_speed1, 0.01)
            s2 = max(current_speed2, 0.01)
            v1 = current_volume1
            v2 = current_volume2

        # Position progression (speed control → playback position interpolation)
        pos1 = np.mod(playback_pos_f1 + np.arange(frames) * s1, len(audio1))
        pos2 = np.mod(playback_pos_f2 + np.arange(frames) * s2, len(audio2))

        idx01 = pos1.astype(np.int64)
        frac1 = pos1 - idx01
        idx11 = (idx01 + 1) % len(audio1)
        idx02 = pos2.astype(np.int64)
        frac2 = pos2 - idx02
        idx12 = (idx02 + 1) % len(audio2)

        b1 = (1 - frac1)[:, None] * audio1[idx01] + frac1[:, None] * audio1[idx11]
        b2 = (1 - frac2)[:, None] * audio2[idx02] + frac2[:, None] * audio2[idx12]
        mixed = b1 * v1 + b2 * v2

        # Clipping for safety
        outdata[:] = np.clip(mixed, -1.0, 1.0)

        playback_pos_f1 = (pos1[-1] + s1) % len(audio1)
        playback_pos_f2 = (pos2[-1] + s2) % len(audio2)

    audio_stream = sd.OutputStream(
        samplerate=sr,
        blocksize=1024,
        channels=1,
        dtype='float32',
        callback=callback
    )
    audio_stream.start()


def stop_audio_stream():
    """Stop and cleanup audio stream"""
    global audio_stream
    if audio_stream:
        audio_stream.stop()
        audio_stream.close()
        audio_stream = None


def get_audio_state():
    """Thread-safe getter for current audio state (for UI updates)"""
    with lock:
        return {
            'volume1': current_volume1,
            'volume2': current_volume2,
            'speed1': current_speed1,
            'speed2': current_speed2
        }


# --- Video Processing Thread ---
class VideoThread(QtCore.QThread):
    frame_ready = QtCore.Signal(QtGui.QImage)

    def __init__(self, model_path):
        super().__init__()
        self.model_path = model_path
        self.running = False

        BaseOptions = mp.tasks.BaseOptions
        opts = mp.tasks.vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=self.model_path),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=2
        )
        self.landmarker = mp.tasks.vision.HandLandmarker.create_from_options(opts)

        # Prefer macOS built-in camera
        self.cap = cv2.VideoCapture(1, cv2.CAP_AVFOUNDATION)
        if not self.cap.isOpened():
            self.cap = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION)

        if self.cap.isOpened():
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            self.cap.set(cv2.CAP_PROP_FPS, 30)
            print(f"카메라 초기화 성공: {self.cap.get(cv2.CAP_PROP_FRAME_WIDTH)}x{self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT)}")
        else:
            print("카메라 초기화 실패")

        # Adaptive volume max tracking
        self.adaptive_max1 = 150.0
        self.adaptive_max2 = 150.0
        self.adapt_decay = 0.002

    def draw_enhanced_overlay(self, frame, left, right, w, h, valid):
        """Draw enhanced video overlay with gesture visualization"""
        if not valid or len(left) < 9 or len(right) < 9:
            self._draw_warning_panel(frame, w, h)
            return

        # Calculate coordinates
        lx1, ly1 = int(left[4].x * w), int(left[4].y * h)  # Left thumb
        lx2, ly2 = int(left[8].x * w), int(left[8].y * h)  # Left index
        rx1, ry1 = int(right[4].x * w), int(right[4].y * h) # Right thumb
        rx2, ry2 = int(right[8].x * w), int(right[8].y * h) # Right index

        # Hand gesture lines (thick and smooth)
        # Left hand thumb-index
        cv2.line(frame, (lx1, ly1), (lx2, ly2), (74, 125, 255), 4, cv2.LINE_AA)
        cv2.circle(frame, (lx1, ly1), 8, (74, 125, 255), -1, cv2.LINE_AA)
        cv2.circle(frame, (lx2, ly2), 8, (74, 125, 255), -1, cv2.LINE_AA)

        # Right hand thumb-index
        cv2.line(frame, (rx1, ry1), (rx2, ry2), (162, 155, 254), 4, cv2.LINE_AA)
        cv2.circle(frame, (rx1, ry1), 8, (162, 155, 254), -1, cv2.LINE_AA)
        cv2.circle(frame, (rx2, ry2), 8, (162, 155, 254), -1, cv2.LINE_AA)

        # Inter-hand connection lines (semi-transparent)
        overlay = frame.copy()
        cv2.line(overlay, (lx1, ly1), (rx1, ry1), (100, 100, 100), 2, cv2.LINE_AA)
        cv2.line(overlay, (lx2, ly2), (rx2, ry2), (100, 100, 100), 2, cv2.LINE_AA)
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

        # HUD panels (left/right split)
        self._draw_hud_panels(frame, w, h)

        # Hand detection status indicator
        self._draw_status_indicator(frame, w, h, True)

    def _draw_warning_panel(self, frame, w, h):
        """Warning panel when hand detection fails"""
        # Semi-transparent center panel
        overlay = frame.copy()
        panel_w, panel_h = 400, 120
        panel_x = (w - panel_w) // 2
        panel_y = (h - panel_h) // 2
        cv2.rectangle(overlay, (panel_x, panel_y), (panel_x + panel_w, panel_y + panel_h),
                     (20, 20, 30), -1)
        cv2.addWeighted(overlay, 0.85, frame, 0.15, 0, frame)

        # Border
        cv2.rectangle(frame, (panel_x, panel_y), (panel_x + panel_w, panel_y + panel_h),
                     (70, 70, 255), 2, cv2.LINE_AA)

        # Warning text
        text = "Both hands required"
        text_korean = "양손을 카메라에 보여주세요"
        cv2.putText(frame, text, (panel_x + 20, panel_y + 45),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, (70, 70, 255), 2, cv2.LINE_AA)
        cv2.putText(frame, text_korean, (panel_x + 20, panel_y + 85),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1, cv2.LINE_AA)

        # Hand detection failure indicator
        self._draw_status_indicator(frame, w, h, False)

    def _draw_hud_panels(self, frame, w, h):
        """Left/right HUD panels"""
        # Left panel
        self._draw_info_panel(frame, 20, 20, f"L: {current_volume1:.2f}",
                             f"{current_speed1:.2f}x", (74, 125, 255))

        # Right panel
        self._draw_info_panel(frame, w - 180, 20, f"R: {current_volume2:.2f}",
                             f"{current_speed2:.2f}x", (162, 155, 254))

    def _draw_info_panel(self, frame, x, y, vol_text, speed_text, color):
        """Individual info panel"""
        # Semi-transparent background
        overlay = frame.copy()
        cv2.rectangle(overlay, (x, y), (x + 160, y + 90), (15, 17, 25), -1)
        cv2.addWeighted(overlay, 0.9, frame, 0.1, 0, frame)

        # Border
        cv2.rectangle(frame, (x, y), (x + 160, y + 90), (31, 35, 50), 2, cv2.LINE_AA)

        # Volume text
        cv2.putText(frame, "Volume", (x + 10, y + 30),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, (184, 188, 200), 1, cv2.LINE_AA)
        cv2.putText(frame, vol_text, (x + 10, y + 55),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)

        # Speed text
        cv2.putText(frame, speed_text, (x + 10, y + 80),
                   cv2.FONT_HERSHEY_SIMPLEX, 0.5, (184, 188, 200), 1, cv2.LINE_AA)

    def _draw_status_indicator(self, frame, w, h, is_active):
        """Hand detection status indicator"""
        # Top-right circular indicator
        center_x, center_y = w - 30, 30
        radius = 10

        if is_active:
            color = (38, 222, 129)  # Green
            cv2.circle(frame, (center_x, center_y), radius, color, -1, cv2.LINE_AA)
            cv2.circle(frame, (center_x, center_y), radius + 3, color, 1, cv2.LINE_AA)
        else:
            color = (255, 71, 87)  # Red
            cv2.circle(frame, (center_x, center_y), radius, color, -1, cv2.LINE_AA)
            # Blinking effect with outer ring
            cv2.circle(frame, (center_x, center_y), radius + 5, color, 2, cv2.LINE_AA)

    def run(self):
        global current_speed1, current_speed2, current_volume1, current_volume2
        global smoothed_speed1, smoothed_speed2, smoothed_volume1, smoothed_volume2

        # Distance clip criteria (lower/upper bounds): prevent noise from too close/far
        SPEED_MIN, SPEED_MAX = 50, 300
        VOL_MIN, VOL_MAX = 20, 150  # VOL_MAX is initial reference (replaced by adaptive)

        TARGET_MAX_VOLUME = 2.0     # Max gesture = volume 2.0

        self.running = True
        frame_count = 0
        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                print(f"카메라에서 프레임을 읽을 수 없습니다. 프레임 #{frame_count}")
                self.cap.release()
                self.cap = cv2.VideoCapture(0, cv2.CAP_AVFOUNDATION)
                if not self.cap.isOpened():
                    print("카메라 재연결 실패")
                    break
                continue

            frame_count += 1
            if frame_count % 100 == 0:
                print(f"프레임 #{frame_count} 처리 중... 크기: {frame.shape if frame is not None else 'None'}")
            frame = cv2.flip(frame, 1)
            h, w, _ = frame.shape

            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB,
                              data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            try:
                res = self.landmarker.detect_for_video(mp_img, int(time.time() * 1000))
            except:
                res = None

            valid = False
            left_hand = None
            right_hand = None

            if res and len(res.hand_landmarks) == 2:
                left_hand, right_hand = sorted(res.hand_landmarks, key=lambda lm: lm[0].x)
                if len(left_hand) >= 9 and len(right_hand) >= 9:
                    # Calculate coordinates
                    lx1, ly1 = int(left_hand[4].x * w), int(left_hand[4].y * h)  # Left thumb
                    lx2, ly2 = int(left_hand[8].x * w), int(left_hand[8].y * h)  # Left index
                    rx1, ry1 = int(right_hand[4].x * w), int(right_hand[4].y * h) # Right thumb
                    rx2, ry2 = int(right_hand[8].x * w), int(right_hand[8].y * h) # Right index

                    # For volume: each hand's thumb-index distance
                    dv1_raw = np.linalg.norm([lx2 - lx1, ly2 - ly1])
                    dv2_raw = np.linalg.norm([rx2 - rx1, ry2 - ry1])
                    dv1 = np.clip(dv1_raw, VOL_MIN, VOL_MAX)
                    dv2 = np.clip(dv2_raw, VOL_MIN, VOL_MAX)

                    # Adaptive max update (preserve recent max, slowly decay)
                    # If new value is larger, immediately reflect; otherwise slowly decrease
                    if dv1_raw > self.adaptive_max1:
                        self.adaptive_max1 = dv1_raw
                    else:
                        self.adaptive_max1 = max(VOL_MIN + 1.0, self.adaptive_max1 * (1.0 - self.adapt_decay))
                    if dv2_raw > self.adaptive_max2:
                        self.adaptive_max2 = dv2_raw
                    else:
                        self.adaptive_max2 = max(VOL_MIN + 1.0, self.adaptive_max2 * (1.0 - self.adapt_decay))

                    # Normalize current hand max gesture to 1.0 → extend to TARGET_MAX_VOLUME (=2.0)
                    denom1 = max(1.0, (self.adaptive_max1 - VOL_MIN))
                    denom2 = max(1.0, (self.adaptive_max2 - VOL_MIN))
                    rs1 = np.clip((dv1 - VOL_MIN) / denom1, 0.0, 1.0)
                    rs2 = np.clip((dv2 - VOL_MIN) / denom2, 0.0, 1.0)
                    vol_target1 = rs1 * TARGET_MAX_VOLUME
                    vol_target2 = rs2 * TARGET_MAX_VOLUME

                    # For speed: inter-hand distance (thumb-thumb, index-index)
                    ds1 = np.clip(np.linalg.norm([rx1 - lx1, ry1 - ly1]), SPEED_MIN, SPEED_MAX)
                    ds2 = np.clip(np.linalg.norm([rx2 - lx2, ry2 - ly2]), SPEED_MIN, SPEED_MAX)
                    rr1 = (ds1 - SPEED_MIN) / (SPEED_MAX - SPEED_MIN)
                    rr2 = (ds2 - SPEED_MIN) / (SPEED_MAX - SPEED_MIN)
                    sp1, sp2 = rr1 * 1.5 + 0.5, rr2 * 1.5 + 0.5  # 0.5x ~ 2.0x

                    # Smoothing
                    smoothed_speed1 = alpha_speed * sp1 + (1 - alpha_speed) * smoothed_speed1
                    smoothed_speed2 = alpha_speed * sp2 + (1 - alpha_speed) * smoothed_speed2
                    smoothed_volume1 = alpha_volume * vol_target1 + (1 - alpha_volume) * smoothed_volume1
                    smoothed_volume2 = alpha_volume * vol_target2 + (1 - alpha_volume) * smoothed_volume2

                    # Update shared variables
                    with lock:
                        current_speed1 = np.clip(smoothed_speed1, 0.05, 2.0)
                        current_speed2 = np.clip(smoothed_speed2, 0.05, 2.0)
                        current_volume1 = np.clip(smoothed_volume1, 0.0, TARGET_MAX_VOLUME)  # Max 2.0
                        current_volume2 = np.clip(smoothed_volume2, 0.0, TARGET_MAX_VOLUME)  # Max 2.0

                    valid = True

            if not valid:
                # Reset to defaults when hands not detected
                with lock:
                    current_speed1 = current_speed2 = 1.0
                    current_volume1 = current_volume2 = 1.0

            # Draw enhanced overlay
            if left_hand is None or right_hand is None:
                left_hand = []
                right_hand = []
            self.draw_enhanced_overlay(frame, left_hand, right_hand, w, h, valid)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h2, w2, ch = rgb.shape
            bytes_per_line = ch * w2
            qt_img = QtGui.QImage(rgb.data, w2, h2, bytes_per_line, QtGui.QImage.Format_RGB888)
            self.frame_ready.emit(qt_img)

        self.cap.release()

    def stop(self):
        self.running = False
        self.wait()
