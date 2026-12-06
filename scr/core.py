"""
ConMusic Core Engine - Audio & Video Processing Logic

This module handles all core functionality:
- Audio loading, streaming, and mixing (Free-DJ and Rhythm modes)
- A song clock that reports what the player is *hearing* right now
- Short sound effects mixed directly in the audio callback
- Hand gesture detection and tracking
- Gesture-to-parameter mapping (volume/speed control)
"""

import ctypes
import ctypes.util
import json
import os
import sys
import threading
import time
import numpy as np
import sounddevice as sd
import scipy.io.wavfile as wav
from scipy import signal
import cv2
import mediapipe as mp
from PySide6 import QtCore, QtGui

SCR_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(SCR_DIR, "hand_landmarker.task")

# --- Global State Variables ---
current_speed1 = current_speed2 = 1.0
current_volume1 = current_volume2 = 1.0
current_valid = False      # both hands visible
current_hands = 0          # number of hands visible (0/1/2)
smoothed_speed1 = smoothed_speed2 = 1.0
smoothed_volume1 = smoothed_volume2 = 1.0
alpha_speed = 0.1
alpha_volume = 0.6
playback_pos_f1 = playback_pos_f2 = 0.0
lock = threading.Lock()
audio_stream = None

# Song clock (Rhythm mode): song position `pos_sec` will reach the speakers at
# monotonic time `heard_at`.
_clock = {"pos_sec": 0.0, "heard_at": 0.0, "valid": False}
_song_finished = False
_sfx_bank = {}
_sfx_voices = []


# --- Audio Processing Functions ---
def load_mono(path):
    """Load WAV file and convert to mono float32 normalized to [-1, 1]"""
    sr, data = wav.read(path)
    if np.issubdtype(data.dtype, np.integer):
        data = data.astype(np.float32) / np.iinfo(data.dtype).max
    else:
        data = data.astype(np.float32)
    if data.ndim > 1:
        data = data.mean(axis=1, keepdims=True)
    else:
        data = data.reshape(-1, 1)
    return sr, data


def resample_to(data, sr_from, sr_to):
    """Resample a (n, 1) mono array so two songs with different rates can be mixed."""
    if sr_from == sr_to:
        return data
    g = np.gcd(int(sr_from), int(sr_to))
    out = signal.resample_poly(data[:, 0], int(sr_to) // g, int(sr_from) // g)
    return out.astype(np.float32).reshape(-1, 1)


def muffle(data, sr, cutoff=450.0):
    """Low-passed copy of a track ('underwater' sound used when the groove drops)."""
    sos = signal.butter(4, cutoff, btype="low", fs=sr, output="sos")
    out = signal.sosfilt(sos, data[:, 0]).astype(np.float32)
    return (out * 1.15).reshape(-1, 1)


def _make_sfx(out_sr):
    def tone(freqs, dur, decay, amp):
        t = np.arange(int(out_sr * dur)) / out_sr
        env = np.exp(-t / decay)
        env[: int(out_sr * 0.002)] *= np.linspace(0, 1, int(out_sr * 0.002))
        y = sum(np.sin(2 * np.pi * f * t) / (k + 1) for k, f in enumerate(freqs))
        return (amp * env * y).astype(np.float32)

    def seq(parts, gap):
        step = int(out_sr * gap)
        total = step * (len(parts) - 1) + max(len(p) for p in parts)
        out = np.zeros(total, dtype=np.float32)
        for i, p in enumerate(parts):
            out[i * step: i * step + len(p)] += p
        return out

    return {
        "hit": tone([1400, 2800], 0.06, 0.015, 0.30),
        "perfect": tone([1760, 2640, 3520], 0.10, 0.025, 0.30),
        "combo": seq([tone([f, f * 2], 0.12, 0.04, 0.25) for f in (1046, 1318, 1568, 2093)], 0.06),
        "start": seq([tone([880, 1760], 0.15, 0.05, 0.25), tone([1318, 2636], 0.25, 0.08, 0.25)], 0.12),
    }


def play_sfx(name):
    """Queue a short sound effect; mixed in the audio callback (low latency)."""
    buf = _sfx_bank.get(name)
    if buf is None:
        return
    with lock:
        if len(_sfx_voices) < 8:
            _sfx_voices.append([buf, 0])


def _mix_sfx(frames):
    """Pop the next `frames` samples of all active SFX voices (callback thread)."""
    out = None
    with lock:
        alive = []
        for v in _sfx_voices:
            buf, off = v
            chunk = buf[off: off + frames]
            if out is None:
                out = np.zeros(frames, dtype=np.float32)
            out[: len(chunk)] += chunk
            v[1] = off + frames
            if v[1] < len(buf):
                alive.append(v)
        _sfx_voices[:] = alive
    return out


def _dac_delay(time_info, fallback):
    try:
        d = float(time_info.outputBufferDacTime - time_info.currentTime)
        if 0.0 <= d < 0.5:
            return d
    except Exception:
        pass
    return fallback


def _open_output_stream(sr, make_callback):
    """Open an output stream, falling back across devices/rates (CoreAudio quirks)."""
    global audio_stream

    # Refresh PortAudio device list so macOS CoreAudio device switches don't leave stale IDs (!obj)
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass

    candidates = [
        (None, sr, 1, 512),
        (None, sr, 2, 512),
    ]
    try:
        out_dev = sd.query_devices(kind='output')
        dev_sr = int(round(out_dev['default_samplerate']))
        dev_ch = max(1, min(2, int(out_dev['max_output_channels'])))
        candidates.extend([
            (None, dev_sr, dev_ch, 512),
            (None, dev_sr, dev_ch, 0),
        ])
    except Exception:
        pass

    try:
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get('max_output_channels', 0) > 0:
                d_sr = int(round(dev['default_samplerate']))
                d_ch = max(1, min(2, int(dev['max_output_channels'])))
                candidates.append((idx, d_sr, d_ch, 0))
    except Exception:
        pass

    last_err = None
    seen = set()
    for dev, out_sr, ch, blocksize in candidates:
        key = (dev, out_sr, ch, blocksize)
        if key in seen:
            continue
        seen.add(key)
        stream = None
        try:
            _sfx_bank.clear()
            _sfx_bank.update(_make_sfx(out_sr))
            holder = {"latency": 0.05}
            stream = sd.OutputStream(
                device=dev,
                samplerate=out_sr,
                blocksize=blocksize,
                channels=ch,
                dtype='float32',
                latency='low',
                callback=make_callback(out_sr, holder),
            )
            holder["latency"] = float(stream.latency) if stream.latency else 0.05
            stream.start()
            audio_stream = stream
            return
        except sd.PortAudioError as e:
            last_err = e
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    raise last_err if last_err is not None else RuntimeError("No usable audio output device found.")


def _ramp(prev, cur, frames):
    if prev == cur:
        return cur
    return np.linspace(prev, cur, frames, endpoint=False, dtype=np.float32)


def start_audio_stream(sr, audio1, audio2):
    """Free-DJ mode: loop two tracks with gesture-controlled speed/volume."""
    global playback_pos_f1, playback_pos_f2
    stop_audio_stream()
    playback_pos_f1 = playback_pos_f2 = 0.0
    a1 = np.ascontiguousarray(audio1[:, 0])
    a2 = np.ascontiguousarray(audio2[:, 0])
    n1, n2 = len(a1), len(a2)

    def make_callback(out_sr, holder):
        sr_ratio = float(sr) / float(out_sr)
        prev = [1.0, 1.0]

        def callback(outdata, frames, time_info, status):
            global playback_pos_f1, playback_pos_f2
            with lock:
                s1 = max(current_speed1, 0.01) * sr_ratio
                s2 = max(current_speed2, 0.01) * sr_ratio
                v1 = float(current_volume1)
                v2 = float(current_volume2)

            # Position progression (speed control → playback position interpolation)
            ramp = np.arange(frames)
            pos1 = np.mod(playback_pos_f1 + ramp * s1, n1)
            pos2 = np.mod(playback_pos_f2 + ramp * s2, n2)

            i1 = pos1.astype(np.int64)
            f1 = pos1 - i1
            i2 = pos2.astype(np.int64)
            f2 = pos2 - i2
            b1 = (1 - f1) * a1[i1] + f1 * a1[(i1 + 1) % n1]
            b2 = (1 - f2) * a2[i2] + f2 * a2[(i2 + 1) % n2]

            # Ramp volume across the block to avoid zipper noise
            mixed = b1 * _ramp(prev[0], v1, frames) + b2 * _ramp(prev[1], v2, frames)
            prev[0], prev[1] = v1, v2

            sfx = _mix_sfx(frames)
            if sfx is not None:
                mixed = mixed + sfx

            # Clipping for safety (broadcasts mono to mono/stereo outdata)
            outdata[:] = np.clip(mixed, -1.0, 1.0)[:, None]

            playback_pos_f1 = (pos1[-1] + s1) % n1
            playback_pos_f2 = (pos2[-1] + s2) % n2

        return callback

    _open_output_stream(sr, make_callback)


def start_rhythm_stream(sr, clean, muffled, lead_in=3.0, stop_at=None, fade=3.0):
    """Rhythm mode: play one song once at 1.0x, cross-fading clean/muffled copies.

    Volumes come from `set_mix()`. Playback starts `lead_in` seconds before
    song time 0 (silence) so the countdown and first notes can approach.
    """
    global _song_finished
    stop_audio_stream()
    a1 = np.ascontiguousarray(clean[:, 0])
    a2 = np.ascontiguousarray(muffled[:, 0])
    n = min(len(a1), len(a2))
    end = n - 2 if stop_at is None else min(n - 2, int(stop_at * sr))
    fade_len = max(1.0, fade * sr)
    state = {"pos": -lead_in * sr}
    with lock:
        _song_finished = False
        _clock.update(pos_sec=-lead_in, heard_at=time.monotonic() + 0.1, valid=False)
        _sfx_voices.clear()

    def make_callback(out_sr, holder):
        ratio = float(sr) / float(out_sr)
        prev = [1.0, 0.0]

        def callback(outdata, frames, time_info, status):
            global _song_finished
            with lock:
                v1 = float(current_volume1)
                v2 = float(current_volume2)

            pos = state["pos"]
            idx = pos + np.arange(frames) * ratio
            fl = np.floor(idx)
            ii = np.clip(fl.astype(np.int64), 0, n - 2)
            fr = (idx - fl).astype(np.float32)
            b1 = (1 - fr) * a1[ii] + fr * a1[ii + 1]
            b2 = (1 - fr) * a2[ii] + fr * a2[ii + 1]
            gain = ((idx >= 0) & (idx < end)) * np.clip((end - idx) / fade_len, 0.0, 1.0)

            mixed = (b1 * _ramp(prev[0], v1, frames) + b2 * _ramp(prev[1], v2, frames)) * gain
            prev[0], prev[1] = v1, v2
            sfx = _mix_sfx(frames)
            if sfx is not None:
                mixed = mixed + sfx
            outdata[:] = np.clip(mixed, -1.0, 1.0).astype(np.float32)[:, None]

            heard_at = time.monotonic() + _dac_delay(time_info, holder["latency"])
            state["pos"] = pos + frames * ratio
            with lock:
                _clock.update(pos_sec=pos / sr, heard_at=heard_at, valid=True)
                if pos >= end:
                    _song_finished = True

        return callback

    _open_output_stream(sr, make_callback)


def set_mix(v1, v2):
    """Rhythm mode: set clean/muffled volumes (callback ramps between blocks)."""
    global current_volume1, current_volume2
    with lock:
        current_volume1 = float(v1)
        current_volume2 = float(v2)


def song_time_at(t_mono):
    """Song time (seconds) the player hears at monotonic time `t_mono`."""
    with lock:
        pos, heard, valid = _clock["pos_sec"], _clock["heard_at"], _clock["valid"]
    if not valid:
        return pos
    # Extrapolate from the last callback; clamp in case the stream stalled.
    return pos + min(t_mono - heard, 0.25)


def song_time():
    return song_time_at(time.monotonic())


def is_song_finished():
    with lock:
        return _song_finished


def stop_audio_stream():
    """Stop and cleanup audio stream"""
    global audio_stream
    if audio_stream:
        audio_stream.stop()
        audio_stream.close()
        audio_stream = None
    with lock:
        _clock["valid"] = False
        _sfx_voices.clear()


def reset_gesture_state():
    """Restore neutral speed/volume before a new session."""
    global current_speed1, current_speed2, current_volume1, current_volume2
    global smoothed_speed1, smoothed_speed2, smoothed_volume1, smoothed_volume2
    global current_valid, current_hands
    with lock:
        current_speed1 = current_speed2 = 1.0
        current_volume1 = current_volume2 = 1.0
        smoothed_speed1 = smoothed_speed2 = 1.0
        smoothed_volume1 = smoothed_volume2 = 1.0
        current_valid = False
        current_hands = 0


def get_audio_state():
    """Thread-safe getter for current audio state (for UI updates)"""
    with lock:
        return {
            'volume1': current_volume1,
            'volume2': current_volume2,
            'speed1': current_speed1,
            'speed2': current_speed2,
            'valid': current_valid,
            'hands': current_hands,
        }


# --- Game Triggers ---
perfect_trigger = False
perfect_timer = 0

def trigger_perfect_effect():
    global perfect_trigger, perfect_timer
    with lock:
        perfect_trigger = True
        perfect_timer = 20

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "config.json",
)


def load_config():
    """Load configuration from project-root config.json if present."""
    if not os.path.exists(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"config.json 읽기 실패 ({e}) — 기본 설정을 사용합니다.")
        return {}


def save_config_value(key, value):
    """Update one key in config.json, keeping the rest."""
    cfg = load_config()
    cfg[key] = value
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        return True
    except Exception as e:
        print(f"config.json 저장 실패: {e}")
        return False


def list_avfoundation_cameras():
    """Return [(index, name, model, device_type), ...] in AVFoundation order."""
    try:
        objc = ctypes.cdll.LoadLibrary(ctypes.util.find_library("objc"))
        ctypes.cdll.LoadLibrary("/System/Library/Frameworks/AVFoundation.framework/AVFoundation")

        objc.objc_getClass.restype = ctypes.c_void_p
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_msgSend.restype = ctypes.c_void_p
        objc.objc_msgSend.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        def sel(name):
            return objc.sel_registerName(name.encode())

        def cls(name):
            return objc.objc_getClass(name.encode())

        def from_nsstr(obj):
            if not obj:
                return ""
            fn = ctypes.cast(
                objc.objc_msgSend,
                ctypes.CFUNCTYPE(ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p),
            )
            b = fn(obj, sel("UTF8String"))
            return b.decode("utf-8", errors="ignore") if b else ""

        nsstr_fn = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p),
        )
        vide = nsstr_fn(cls("NSString"), sel("stringWithUTF8String:"), b"vide")

        devices_fn = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
        )
        arr = devices_fn(cls("AVCaptureDevice"), sel("devicesWithMediaType:"), vide)
        if not arr:
            return []

        cnt_fn = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p),
        )
        idx_fn = ctypes.cast(
            objc.objc_msgSend,
            ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong),
        )

        cnt = cnt_fn(arr, sel("count"))
        cameras = []
        for i in range(cnt):
            dev = idx_fn(arr, sel("objectAtIndex:"), i)
            name = from_nsstr(objc.objc_msgSend(dev, sel("localizedName")))
            model = from_nsstr(objc.objc_msgSend(dev, sel("modelID")))
            dev_type = from_nsstr(objc.objc_msgSend(dev, sel("deviceType")))
            cameras.append((i, name, model, dev_type))
        return cameras
    except Exception:
        return []


def _get_builtin_camera_indices():
    """Return AVFoundation camera indices prioritizing the built-in MacBook camera and excluding iPhone/Continuity."""
    cameras = list_avfoundation_cameras()
    if not cameras:
        return [0]

    builtin = []
    others = []
    for i, name, model, dev_type in cameras:
        combined = f"{name} {model} {dev_type}".lower()
        # Never select iPhone/iPad Continuity Camera or Desk View
        if any(bad in combined for bad in ("iphone", "ipad", "continuity", "desk view")):
            continue

        if "builtin" in dev_type.lower() or "facetime" in combined or "built-in" in combined:
            builtin.append(i)
        else:
            others.append(i)

    result = builtin + others
    return result if result else [0]


IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")
WINDOWS_MAX_CAMERA_INDEX = 5  # probe indices 0..4 when auto-selecting on Windows


def _camera_backends():
    """OpenCV capture backends to try, in order, for this OS.

    macOS: AVFoundation. Windows: DirectShow opens fast and works with most
    USB/built-in webcams; Media Foundation is the fallback for cameras that
    only expose MSMF. CAP_ANY last as a catch-all.
    """
    if IS_MAC:
        return [("AVFoundation", cv2.CAP_AVFOUNDATION), ("기본", cv2.CAP_ANY)]
    if IS_WINDOWS:
        return [
            ("DirectShow", cv2.CAP_DSHOW),
            ("MediaFoundation", cv2.CAP_MSMF),
            ("기본", cv2.CAP_ANY),
        ]
    return [("V4L2", cv2.CAP_V4L2), ("기본", cv2.CAP_ANY)]


def _auto_camera_indices():
    """Camera indices to try when config.json has no `camera_index`."""
    if IS_MAC:
        return _get_builtin_camera_indices()
    return list(range(WINDOWS_MAX_CAMERA_INDEX if IS_WINDOWS else 3))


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


# --- Video Processing Thread ---
class VideoThread(QtCore.QThread):
    """Camera capture + MediaPipe inference.

    mode="dj":     gesture → volume/speed globals, OpenCV overlay on the frame.
    mode="rhythm": no gesture→audio mapping; emits `hands_ready` with
                   normalized fingertip/landmark coords and the capture time,
                   the Qt stage widget draws everything.
    """
    frame_ready = QtCore.Signal(QtGui.QImage)
    hands_ready = QtCore.Signal(object)

    def __init__(self, model_path=MODEL_PATH, mode="dj"):
        super().__init__()
        self.model_path = model_path
        self.mode = mode
        self.running = False
        self.cap = None
        self._cam_index = None
        self.landmarker = None
        self._swap_labels = bool(load_config().get("swap_handedness", False))

        # Floating bubble particles (spawn from fingertips when volume high)
        self.particles = []
        self._particle_rng = np.random.default_rng()
        self._hue_phase = 0.0

    def _create_landmarker(self):
        BaseOptions = mp.tasks.BaseOptions
        # Read the model in Python and hand MediaPipe the bytes: on Windows its
        # native file loader cannot open paths with non-ASCII (e.g. Korean) characters.
        with open(self.model_path, "rb") as f:
            model_bytes = f.read()
        opts = mp.tasks.vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=model_bytes),
            running_mode=mp.tasks.vision.RunningMode.VIDEO,
            num_hands=2
        )
        return mp.tasks.vision.HandLandmarker.create_from_options(opts)

    def _open_working_camera(self):
        """Open camera configured in config.json (`camera_index`), or auto-select non-Continuity camera."""
        if self.cap is not None:
            try:
                self.cap.release()
            except Exception:
                pass
            self.cap = None

        if IS_MAC:
            cameras = list_avfoundation_cameras()
            if cameras:
                print("감지된 카메라 목록:")
                for i, name, _model, dev_type in cameras:
                    print(f"  - index {i}: {name} ({dev_type})")

        cfg = load_config()
        cfg_idx = cfg.get("camera_index")
        if isinstance(cfg_idx, int) and not isinstance(cfg_idx, bool) and cfg_idx >= 0:
            print(f"config.json 설정 카메라 사용: index={cfg_idx}")
            if IS_MAC:
                # macOS: strict, so an iPhone Continuity camera is never picked by accident.
                indices = [cfg_idx]
            else:
                # Windows/Linux: try the configured index first, then fall back to the others.
                indices = [cfg_idx] + [i for i in _auto_camera_indices() if i != cfg_idx]
        else:
            indices = _auto_camera_indices()
        if self._cam_index in indices:
            indices.remove(self._cam_index)
            indices.insert(0, self._cam_index)

        for idx in indices:
            for backend_name, backend in _camera_backends():
                if not self.running:
                    return False
                cap = self._try_open_camera(idx, backend)
                if cap is None:
                    continue
                self.cap = cap
                self._cam_index = idx
                print(
                    f"카메라 초기화 성공 (index={idx}, {backend_name}): "
                    f"{cap.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{cap.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f}"
                )
                return True

        print(
            "카메라 초기화 실패: 사용할 수 있는 카메라를 찾지 못했습니다. "
            f"(시도한 index: {indices})"
        )
        if IS_WINDOWS:
            print(
                "  - Windows 설정 > 개인 정보 및 보안 > 카메라 에서 "
                "'데스크톱 앱이 카메라에 액세스하도록 허용'이 켜져 있는지 확인하세요.\n"
                "  - Zoom/Teams/카메라 앱 등 다른 프로그램이 카메라를 쓰고 있으면 닫아 주세요.\n"
                "  - 외장 카메라를 쓰려면 config.json 의 camera_index 를 1, 2 … 로 바꿔 보세요."
            )
        return False

    def _try_open_camera(self, idx, backend):
        """Open camera `idx` with `backend` and wait for a real frame; return the capture or None."""
        cap = cv2.VideoCapture(idx, backend)
        if not cap.isOpened():
            cap.release()
            return None

        if IS_WINDOWS:
            # Every set() on Windows rebuilds the capture graph (~1s each), and
            # webcams already default to 640x480@30fps — only change what differs.
            if (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) != (640, 480):
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        else:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            cap.set(cv2.CAP_PROP_FPS, 30)

        # Allow warm-up frames for camera sensor startup
        for _ in range(25):
            if not self.running:
                break
            ret, frame = cap.read()
            if ret and frame is not None and frame.size > 0:
                return cap
            time.sleep(0.05)

        cap.release()
        return None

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

    def draw_enhanced_overlay(self, frame, hands, w, h):
        """Neon overlay for whichever hands are visible (DJ mode)."""
        # Always advance particles so they keep rising even if a hand drops out
        self._hue_phase = (self._hue_phase + 0.008) % 1.0
        self._update_particles()

        pts = {}
        for side, lm in hands.items():
            pts[side] = (
                (int(lm[4].x * w), int(lm[4].y * h)),   # thumb tip
                (int(lm[8].x * w), int(lm[8].y * h)),   # index tip
            )

        # Laser connections between the hands
        if "left" in pts and "right" in pts:
            overlay = frame.copy()
            cv2.line(overlay, pts["left"][0], pts["right"][0], (255, 200, 100), 1, cv2.LINE_AA)
            cv2.line(overlay, pts["left"][1], pts["right"][1], (255, 200, 100), 1, cv2.LINE_AA)
            cv2.addWeighted(overlay, 0.5, frame, 0.5, 0, frame)

        styles = {
            "left": (current_volume1, (255, 229, 0), 0.0),    # BGR Cyber Cyan
            "right": (current_volume2, (109, 42, 255), 0.5),  # BGR Neon Pink
        }
        for side, (thumb, index) in pts.items():
            vol, color, hue = styles[side]
            v = max(0.0, min(2.0, float(vol)))
            thick = 2 + int(v * 4)
            cv2.line(frame, thumb, index, tuple(int(c * 0.5) for c in color), thick + 4, cv2.LINE_AA)
            cv2.line(frame, thumb, index, color, thick, cv2.LINE_AA)
            self._draw_glow_dot(frame, thumb[0], thumb[1], color, radius=10)
            self._draw_glow_dot(frame, index[0], index[1], color, radius=10)

            # Spawn sparks from fingertips — rate scales with volume
            spawn = int(v * 2.2)
            if spawn > 0:
                self._spawn_particles(index[0], index[1], spawn, self._hue_phase + hue)
                self._spawn_particles(thumb[0], thumb[1], max(1, spawn // 2), self._hue_phase + hue + 0.1)

        self._draw_particles(frame)
        self._draw_perfect_effect(frame, w, h)

    def _update_dj_gestures(self, hands, w, h):
        """Map visible hands to volume/speed globals with EMA smoothing."""
        global current_speed1, current_speed2, current_volume1, current_volume2
        global smoothed_speed1, smoothed_speed2, smoothed_volume1, smoothed_volume2
        global current_valid, current_hands

        TARGET_MAX_VOLUME = 2.0     # Max gesture = volume 2.0

        def palm(lm):
            # Scale-invariant reference: wrist → middle-finger MCP
            return max(10.0, float(np.hypot((lm[0].x - lm[9].x) * w, (lm[0].y - lm[9].y) * h)))

        def pinch_volume(lm):
            d = np.hypot((lm[8].x - lm[4].x) * w, (lm[8].y - lm[4].y) * h)
            # Typical ratio: 0.2 (closed) ~ 1.0 (fully open)
            return float(np.clip((d / palm(lm) - 0.2) / 0.8, 0.0, 1.0)) * TARGET_MAX_VOLUME

        # A missing hand glides back to neutral instead of jumping
        vol_target1 = pinch_volume(hands["left"]) if "left" in hands else 1.0
        vol_target2 = pinch_volume(hands["right"]) if "right" in hands else 1.0

        sp = 1.0
        if "left" in hands and "right" in hands:
            l, r = hands["left"], hands["right"]
            avg_palm = (palm(l) + palm(r)) / 2.0
            ds = np.hypot((r[4].x - l[4].x) * w, (r[4].y - l[4].y) * h)
            # Typical ratio: hands close = 0.5, hands wide apart = 4.0
            r_vel = np.clip((ds / avg_palm - 0.5) / 3.5, 0.0, 1.0)
            sp = float(r_vel * 1.5 + 0.5)  # 0.5x ~ 2.0x

        smoothed_speed1 = alpha_speed * sp + (1 - alpha_speed) * smoothed_speed1
        smoothed_speed2 = alpha_speed * sp + (1 - alpha_speed) * smoothed_speed2
        smoothed_volume1 = alpha_volume * vol_target1 + (1 - alpha_volume) * smoothed_volume1
        smoothed_volume2 = alpha_volume * vol_target2 + (1 - alpha_volume) * smoothed_volume2

        with lock:
            current_speed1 = float(np.clip(smoothed_speed1, 0.05, 2.0))
            current_speed2 = float(np.clip(smoothed_speed2, 0.05, 2.0))
            current_volume1 = float(np.clip(smoothed_volume1, 0.0, TARGET_MAX_VOLUME))
            current_volume2 = float(np.clip(smoothed_volume2, 0.0, TARGET_MAX_VOLUME))
            current_valid = len(hands) == 2
            current_hands = len(hands)

    def run(self):
        global current_valid, current_hands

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
                if not self._open_working_camera():
                    time.sleep(0.3)
                    continue
                fail_count = 0

            ret, frame = self.cap.read()
            t_cap = time.monotonic()
            if not ret or frame is None:
                fail_count += 1
                if fail_count >= 15:
                    print(f"카메라에서 프레임을 읽을 수 없습니다. 재연결 시도... (프레임 #{frame_count})")
                    self._open_working_camera()
                    fail_count = 0
                else:
                    time.sleep(0.03)
                continue
            fail_count = 0

            frame_count += 1
            frame = cv2.flip(frame, 1)
            h, w, _ = frame.shape

            mp_img = mp.Image(image_format=mp.ImageFormat.SRGB,
                              data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
            try:
                ts_ms = max(last_ts_ms + 1, int(time.monotonic() * 1000))
                last_ts_ms = ts_ms
                res = self.landmarker.detect_for_video(mp_img, ts_ms)
            except Exception:
                res = None

            hands = assign_hands(res, self._swap_labels)

            if self.mode == "rhythm":
                with lock:
                    current_valid = len(hands) == 2
                    current_hands = len(hands)
                payload = {"t": t_cap, "aspect": w / float(h)}
                for side, lm in hands.items():
                    payload[side] = {
                        "tip": (lm[8].x, lm[8].y),
                        "pts": [(p.x, p.y) for p in lm],
                    }
                self.hands_ready.emit(payload)
            else:
                self._update_dj_gestures(hands, w, h)
                self.draw_enhanced_overlay(frame, hands, w, h)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h2, w2, ch = rgb.shape
            bytes_per_line = ch * w2
            qt_img = QtGui.QImage(rgb.data, w2, h2, bytes_per_line, QtGui.QImage.Format_RGB888).copy()
            self.frame_ready.emit(qt_img)

        if self.cap is not None:
            self.cap.release()
            self.cap = None
        if self.landmarker is not None:
            try:
                self.landmarker.close()
            except Exception:
                pass
            self.landmarker = None

    def stop(self):
        self.running = False
        self.wait()
