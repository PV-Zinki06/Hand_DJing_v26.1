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
current_valid = False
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
            'speed2': current_speed2,
            'valid': current_valid
        }



# --- Game Triggers ---
perfect_trigger = False
perfect_timer = 0

def trigger_perfect_effect():
    global perfect_trigger, perfect_timer
    with lock:
        perfect_trigger = True
        perfect_timer = 20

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

        # Floating bubble particles (spawn from fingertips when volume high)
        self.particles = []
        self._particle_rng = np.random.default_rng()
        self._hue_phase = 0.0

    def _rainbow_bgr(self, t):
        """Return Cyberpunk neon colors (Cyan/Blue/Magenta/Purple) based on t."""
        # Cyan: 0, 229, 255 -> BGR (255, 229, 0)
        # Magenta: 255, 42, 109 -> BGR (109, 42, 255)
        # We blend between them based on t
        t_cycle = (np.sin(t * np.pi * 2) + 1) / 2.0
        c1 = np.array([255, 229, 0])
        c2 = np.array([109, 42, 255])
        c = c1 * t_cycle + c2 * (1 - t_cycle)
        return int(c[0]), int(c[1]), int(c[2])

    def _spawn_particles(self, x, y, count, base_hue):
        # Spawn fast neon sparks
        for _ in range(count):
            angle = self._particle_rng.uniform(-np.pi, 0.0)
            speed = self._particle_rng.uniform(4.0, 10.0)
            drift = self._particle_rng.uniform(-2.0, 2.0)
            self.particles.append({
                "x": float(x) + self._particle_rng.uniform(-2, 2),
                "y": float(y) + self._particle_rng.uniform(-2, 2),
                "px": float(x),
                "py": float(y),
                "vx": float(np.cos(angle)) * drift,
                "vy": -abs(float(np.sin(angle)) * speed) - 2.0,
                "life": 1.0,
                "size": int(self._particle_rng.integers(2, 5)),
                "color": self._rainbow_bgr(base_hue + self._particle_rng.uniform(-0.1, 0.1)),
            })

    def _update_particles(self):
        for p in self.particles:
            p["px"] = p["x"]
            p["py"] = p["y"]
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["vy"] *= 0.92  # sharp slow-down (electric spark feel)
            p["vx"] *= 0.92
            p["life"] -= 0.04
        self.particles = [p for p in self.particles if p["life"] > 0.0]
        if len(self.particles) > 220:
            self.particles = self.particles[-220:]

    def _draw_particles(self, frame):
        for p in self.particles:
            alpha = max(0.0, min(1.0, p["life"]))
            c = p["color"]
            faded = (int(c[0] * alpha), int(c[1] * alpha), int(c[2] * alpha))
            thick = max(1, int(p["size"] * alpha))
            cv2.line(frame, (int(p["px"]), int(p["py"])), (int(p["x"]), int(p["y"])), faded, thick, cv2.LINE_AA)

    def _draw_glow_dot(self, frame, x, y, color, radius=10):
        """A futuristic neon node target."""
        halo = tuple(int(c * 0.4) for c in color)
        cv2.circle(frame, (x, y), radius + 4, halo, 2, cv2.LINE_AA)
        # Inner diamond/cross style
        cv2.line(frame, (x - radius, y), (x + radius, y), color, 2, cv2.LINE_AA)
        cv2.line(frame, (x, y - radius), (x, y + radius), color, 2, cv2.LINE_AA)
        cv2.circle(frame, (x, y), int(radius/2), (255, 255, 255), -1, cv2.LINE_AA)

    def _draw_perfect_effect(self, frame, w, h):
        """Draw the one-shot PERFECT overlay requested by the UI mission logic."""
        global perfect_trigger, perfect_timer

        with lock:
            if not perfect_trigger:
                return

            perfect_timer -= 1
            timer = perfect_timer
            if perfect_timer <= 0:
                perfect_trigger = False

        alpha = max(0.0, timer / 20.0)
        overlay = frame.copy()
        cv2.rectangle(overlay, (0, 0), (w, h), (255, 255, 255), -1)
        cv2.addWeighted(overlay, alpha * 0.4, frame, 1.0, 0, frame)

        text = "PERFECT!"
        font = cv2.FONT_HERSHEY_DUPLEX
        scale = 2.0 + (1.0 - alpha) * 0.5
        text_size = cv2.getTextSize(text, font, scale, 4)[0]
        cx = (w - text_size[0]) // 2
        cy = h // 2

        cv2.putText(frame, text, (cx, cy), font, scale, (109, 42, 255), 8, cv2.LINE_AA)
        cv2.putText(frame, text, (cx, cy), font, scale, (255, 229, 0), 3, cv2.LINE_AA)

        if timer == 19:
            self._spawn_particles(w // 2, h // 2, 80, 0.8)

    def draw_enhanced_overlay(self, frame, left, right, w, h, valid):
        """Playful overlay: rainbow bubbles + glowy fingertips."""
        # Always advance particles so they keep rising even if a hand drops out
        self._hue_phase = (self._hue_phase + 0.008) % 1.0
        self._update_particles()

        if not valid or len(left) < 9 or len(right) < 9:
            self._draw_particles(frame)
            self._draw_perfect_effect(frame, w, h)
            self._draw_warning_panel(frame, w, h)
            return

        lx1, ly1 = int(left[4].x * w), int(left[4].y * h)
        lx2, ly2 = int(left[8].x * w), int(left[8].y * h)
        rx1, ry1 = int(right[4].x * w), int(right[4].y * h)
        rx2, ry2 = int(right[8].x * w), int(right[8].y * h)

        # Laser connections
        overlay = frame.copy()
        cv2.line(overlay, (lx1, ly1), (rx1, ry1), (255, 200, 100), 1, cv2.LINE_AA) # faint sync line
        cv2.line(overlay, (lx2, ly2), (rx2, ry2), (255, 200, 100), 1, cv2.LINE_AA)
        cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

        # Volume lines
        v1 = max(0.0, min(2.0, current_volume1))
        v2 = max(0.0, min(2.0, current_volume2))
        thick_l = 2 + int(v1 * 4)
        thick_r = 2 + int(v2 * 4)
        left_color = (255, 229, 0)   # BGR Cyber Cyan
        right_color = (109, 42, 255) # BGR Neon Pink

        # Outer glow line
        cv2.line(frame, (lx1, ly1), (lx2, ly2), tuple(int(c*0.5) for c in left_color), thick_l + 4, cv2.LINE_AA)
        cv2.line(frame, (rx1, ry1), (rx2, ry2), tuple(int(c*0.5) for c in right_color), thick_r + 4, cv2.LINE_AA)

        cv2.line(frame, (lx1, ly1), (lx2, ly2), left_color, thick_l, cv2.LINE_AA)
        cv2.line(frame, (rx1, ry1), (rx2, ry2), right_color, thick_r, cv2.LINE_AA)

        self._draw_glow_dot(frame, lx1, ly1, left_color, radius=10)
        self._draw_glow_dot(frame, lx2, ly2, left_color, radius=10)
        self._draw_glow_dot(frame, rx1, ry1, right_color, radius=10)
        self._draw_glow_dot(frame, rx2, ry2, right_color, radius=10)

        # Spawn bubbles from fingertips — rate scales with volume
        spawn_l = int(v1 * 2.2)
        spawn_r = int(v2 * 2.2)
        if spawn_l > 0:
            self._spawn_particles(lx2, ly2, spawn_l, self._hue_phase)
            self._spawn_particles(lx1, ly1, max(1, spawn_l // 2), self._hue_phase + 0.1)
        if spawn_r > 0:
            self._spawn_particles(rx2, ry2, spawn_r, self._hue_phase + 0.5)
            self._spawn_particles(rx1, ry1, max(1, spawn_r // 2), self._hue_phase + 0.6)

        self._draw_particles(frame)
        self._draw_perfect_effect(frame, w, h)

    def _draw_warning_panel(self, frame, w, h):
        """Cyber HUD warning panel."""
        overlay = frame.copy()
        panel_w, panel_h = 440, 100
        px = (w - panel_w) // 2
        py = (h - panel_h) // 2
        # Dark glass bg
        cv2.rectangle(overlay, (px, py), (px + panel_w, py + panel_h), (20, 10, 25), -1)
        cv2.addWeighted(overlay, 0.7, frame, 0.3, 0, frame)
        
        # Neon Border
        cv2.rectangle(frame, (px, py), (px + panel_w, py + panel_h), (255, 42, 109), 2, cv2.LINE_AA)
        
        # Crosshair accents
        cv2.line(frame, (px-10, py), (px+10, py), (0, 229, 255), 2)
        cv2.line(frame, (px+panel_w-10, py+panel_h), (px+panel_w+10, py+panel_h), (0, 229, 255), 2)



    def run(self):
        global current_speed1, current_speed2, current_volume1, current_volume2
        global smoothed_speed1, smoothed_speed2, smoothed_volume1, smoothed_volume2
        global current_valid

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

                    # For scale-invariant gesture, measure palm size
                    palm_l = np.linalg.norm([left_hand[0].x*w - left_hand[9].x*w, left_hand[0].y*h - left_hand[9].y*h])
                    palm_r = np.linalg.norm([right_hand[0].x*w - right_hand[9].x*w, right_hand[0].y*h - right_hand[9].y*h])
                    palm_l = max(palm_l, 10.0)
                    palm_r = max(palm_r, 10.0)

                    # For volume: ratio of thumb-index distance to palm size
                    dv1_raw = np.linalg.norm([lx2 - lx1, ly2 - ly1])
                    dv2_raw = np.linalg.norm([rx2 - rx1, ry2 - ry1])
                    
                    # Typical ratio: 0.2 (closed) ~ 1.0 (fully open)
                    r_vol1 = np.clip((dv1_raw / palm_l - 0.2) / 0.8, 0.0, 1.0)
                    r_vol2 = np.clip((dv2_raw / palm_r - 0.2) / 0.8, 0.0, 1.0)
                    
                    vol_target1 = r_vol1 * TARGET_MAX_VOLUME
                    vol_target2 = r_vol2 * TARGET_MAX_VOLUME

                    # For speed: ratio of inter-hand distance to average palm size
                    avg_palm = (palm_l + palm_r) / 2.0
                    ds1 = np.linalg.norm([rx1 - lx1, ry1 - ly1])
                    if ds1 > 0:
                        # Typical ratio: hands close = 0.5, hands wide apart = 4.0
                        r_vel = np.clip((ds1 / avg_palm - 0.5) / 3.5, 0.0, 1.0)
                        sp1 = sp2 = r_vel * 1.5 + 0.5  # 0.5x ~ 2.0x
                    else:
                        sp1 = sp2 = 1.0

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
                        current_valid = True

                    valid = True

            if not valid:
                # Reset to defaults when hands not detected
                with lock:
                    current_speed1 = current_speed2 = 1.0
                    current_volume1 = current_volume2 = 1.0
                    current_valid = False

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
