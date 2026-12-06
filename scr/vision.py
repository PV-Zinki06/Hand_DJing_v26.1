"""
Camera capture + MediaPipe hand tracking on a QThread.

mode="dj":     gestures → speed/volume (smoothed, published to `audio`), and
               the neon OpenCV overlay is drawn onto the frame.
mode="rhythm": no gesture→audio mapping; emits `hands_ready` with normalized
               landmarks and the capture time. StageWidget draws everything.

Gesture → audio mapping (DJ):
- left/right hand thumb↔index distance, relative to palm size → track 1/2 volume (0–2.0)
- distance between the two thumbs, relative to palm size → speed (0.5x–2.0x);
  with fewer than two hands the speed glides back to 1.0x
"""

import time

import cv2
import mediapipe as mp
import numpy as np
from PySide6 import QtCore, QtGui

import audio
import camera
from config import MODEL_PATH, camera_index, load_config
from overlay import DJOverlay

# EMA smoothing per camera frame. Tuned to avoid audible jitter: speed changes
# are smeared heavily (pitch wobble is very noticeable), volume reacts fast.
ALPHA_SPEED = 0.1
ALPHA_VOLUME = 0.6

READ_FAILS_BEFORE_REOPEN = 15


def assign_hands(res, swap_labels=False):
    """Return {"left": landmarks, "right": landmarks} (either may be missing).

    Two hands: split by wrist x on the mirrored frame, so the hand on the
    screen's left side always drives the cyan/left channel even if the
    handedness classifier flickers. One hand: use MediaPipe's handedness label
    (the frame is mirrored before inference, which is what the model expects),
    falling back to screen side.
    """
    out = {}
    if not res or not res.hand_landmarks:
        return out
    lms = [lm for lm in res.hand_landmarks if len(lm) >= 21]
    if len(lms) >= 2:
        a, b = sorted(lms[:2], key=lambda lm: lm[0].x)
        out["left"], out["right"] = a, b
    elif len(lms) == 1:
        lm = lms[0]
        side = None
        try:
            label = res.handedness[0][0].category_name.lower()
            if label in ("left", "right"):
                side = label
                if swap_labels:
                    side = "right" if side == "left" else "left"
        except Exception:
            pass
        if side is None:
            side = "left" if lm[0].x < 0.5 else "right"
        out[side] = lm
    return out


# --- DJ gesture math (pixel space so the aspect ratio is respected) ---
def _palm_px(lm, w, h):
    """Wrist → middle-finger MCP length: a scale reference independent of camera distance."""
    return max(10.0, float(np.hypot((lm[0].x - lm[9].x) * w, (lm[0].y - lm[9].y) * h)))


def pinch_volume(lm, w, h):
    """Thumb↔index distance / palm: ~0.2 (closed) .. ~1.0 (open) → 0 .. MAX_VOLUME."""
    d = np.hypot((lm[8].x - lm[4].x) * w, (lm[8].y - lm[4].y) * h)
    return float(np.clip((d / _palm_px(lm, w, h) - 0.2) / 0.8, 0.0, 1.0)) * audio.MAX_VOLUME


def spread_speed(left, right, w, h):
    """Thumb↔thumb distance / palm: ~0.5 (together) .. ~4.0 (wide) → 0.5x .. 2.0x."""
    palm = (_palm_px(left, w, h) + _palm_px(right, w, h)) / 2.0
    d = np.hypot((right[4].x - left[4].x) * w, (right[4].y - left[4].y) * h)
    k = np.clip((d / palm - 0.5) / 3.5, 0.0, 1.0)
    return float(k * 1.5 + 0.5)


class VideoThread(QtCore.QThread):
    frame_ready = QtCore.Signal(QtGui.QImage)
    hands_ready = QtCore.Signal(object)

    def __init__(self, mode="dj", model_path=MODEL_PATH):
        super().__init__()
        self.mode = mode
        self.model_path = model_path
        self.running = False
        self.cap = None
        self._cam_index = None
        self.landmarker = None

        cfg = load_config()
        self._swap_labels = bool(cfg["swap_handedness"])
        self._configured_cam = camera_index(cfg)

        # DJ mode
        self.overlay = DJOverlay()
        self._smooth = {"speed": 1.0, "volume1": 1.0, "volume2": 1.0}

    # --- public (UI thread) ---
    def trigger_perfect_effect(self):
        self.overlay.trigger_perfect()

    def stop(self):
        self.running = False
        self.wait()

    # --- setup ---
    def _create_landmarker(self):
        # Hand MediaPipe the model bytes rather than a path: on Windows its
        # native file loader cannot open paths with non-ASCII (e.g. Korean) characters.
        with open(self.model_path, "rb") as f:
            model_bytes = f.read()
        opts = mp.tasks.vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_buffer=model_bytes),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=2,
        )
        return mp.tasks.vision.HandLandmarker.create_from_options(opts)

    def _reopen_camera(self):
        self._release_camera()
        self.cap, idx = camera.open_camera(
            self._configured_cam, self._cam_index, keep_going=lambda: self.running
        )
        if idx is not None:
            self._cam_index = idx
        return self.cap is not None

    def _release_camera(self):
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

    # --- per-frame work ---
    def _update_dj_gestures(self, hands, w, h):
        """Map visible hands to speed/volume with EMA smoothing and publish them."""
        # A missing hand glides back to neutral instead of jumping
        target_v1 = pinch_volume(hands["left"], w, h) if "left" in hands else 1.0
        target_v2 = pinch_volume(hands["right"], w, h) if "right" in hands else 1.0
        target_speed = spread_speed(hands["left"], hands["right"], w, h) if len(hands) == 2 else 1.0

        s = self._smooth
        s["speed"] += ALPHA_SPEED * (target_speed - s["speed"])
        s["volume1"] += ALPHA_VOLUME * (target_v1 - s["volume1"])
        s["volume2"] += ALPHA_VOLUME * (target_v2 - s["volume2"])
        audio.set_gestures(s["speed"], s["volume1"], s["volume2"], len(hands))

    def _emit_rhythm_hands(self, hands, t_cap, w, h):
        audio.set_hands(len(hands))
        payload = {"t": t_cap, "aspect": w / float(h)}
        for side, lm in hands.items():
            payload[side] = {
                "tip": (lm[8].x, lm[8].y),
                "pts": [(p.x, p.y) for p in lm],
            }
        self.hands_ready.emit(payload)

    def _emit_frame(self, frame_bgr):
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        h, w, ch = rgb.shape
        img = QtGui.QImage(rgb.data, w, h, ch * w, QtGui.QImage.Format_RGB888).copy()
        self.frame_ready.emit(img)

    def run(self):
        self.running = True
        try:
            self.landmarker = self._create_landmarker()
        except Exception as e:
            print(f"손 인식 모델 로드 실패: {e}")
            self.running = False
            return

        frame_count = 0
        fail_count = 0
        last_ts_ms = 0

        while self.running:
            if self.cap is None or not self.cap.isOpened():
                if not self._reopen_camera():
                    time.sleep(0.3)
                    continue
                fail_count = 0

            ret, frame = self.cap.read()
            t_cap = time.monotonic()
            if not ret or frame is None:
                fail_count += 1
                if fail_count >= READ_FAILS_BEFORE_REOPEN:
                    print(f"카메라에서 프레임을 읽을 수 없습니다. 재연결 시도... (프레임 #{frame_count})")
                    self._reopen_camera()
                    fail_count = 0
                else:
                    time.sleep(0.03)
                continue
            fail_count = 0
            frame_count += 1

            frame = cv2.flip(frame, 1)  # mirror: the screen behaves like a mirror
            h, w = frame.shape[:2]

            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB,
                              data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            try:
                # VIDEO mode requires strictly increasing timestamps
                ts_ms = max(last_ts_ms + 1, int(time.monotonic() * 1000))
                last_ts_ms = ts_ms
                res = self.landmarker.detect_for_video(mp_img, ts_ms)
            except Exception:
                res = None

            hands = assign_hands(res, self._swap_labels)

            if self.mode == "rhythm":
                self._emit_rhythm_hands(hands, t_cap, w, h)
            else:
                self._update_dj_gestures(hands, w, h)
                mix = audio.get_mix()
                self.overlay.draw(frame, hands, {"left": mix["volume1"], "right": mix["volume2"]})

            self._emit_frame(frame)

        self._release_camera()
        if self.landmarker is not None:
            try:
                self.landmarker.close()
            except Exception:
                pass
            self.landmarker = None
