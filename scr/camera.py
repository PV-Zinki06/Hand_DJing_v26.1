"""
Camera discovery and opening, per OS.

- macOS: AVFoundation. The built-in camera is preferred and iPhone/iPad
  Continuity cameras are never auto-selected (they hijack index 0 when an
  iPhone is nearby). A `camera_index` in config.json is used strictly.
- Windows: DirectShow first (opens fast, works with most webcams), then
  Media Foundation, then CAP_ANY. Indices 0..4 are probed; a configured
  `camera_index` is tried first and the others are fallbacks.
- Linux: V4L2, then CAP_ANY.
"""

import ctypes
import ctypes.util
import time

import cv2

from config import IS_MAC, IS_WINDOWS

FRAME_W, FRAME_H = 640, 480
WINDOWS_PROBE_INDICES = 5  # probe 0..4 when auto-selecting on Windows
LINUX_PROBE_INDICES = 3
WARMUP_TRIES = 25          # x 50ms: wait up to ~1.25s for the first real frame


# --- macOS device listing (AVFoundation via the Objective-C runtime) ---
def list_avfoundation_cameras():
    """Return [(index, name, model, device_type), ...] in AVFoundation order (macOS only)."""
    if not IS_MAC:
        return []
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

        def msg(restype, *argtypes):
            return ctypes.cast(
                objc.objc_msgSend,
                ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes),
            )

        utf8 = msg(ctypes.c_char_p)

        def from_nsstr(obj):
            if not obj:
                return ""
            b = utf8(obj, sel("UTF8String"))
            return b.decode("utf-8", errors="ignore") if b else ""

        vide = msg(ctypes.c_void_p, ctypes.c_char_p)(
            cls("NSString"), sel("stringWithUTF8String:"), b"vide"
        )
        arr = msg(ctypes.c_void_p, ctypes.c_void_p)(
            cls("AVCaptureDevice"), sel("devicesWithMediaType:"), vide
        )
        if not arr:
            return []

        count = msg(ctypes.c_ulong)(arr, sel("count"))
        at_index = msg(ctypes.c_void_p, ctypes.c_ulong)
        cameras = []
        for i in range(count):
            dev = at_index(arr, sel("objectAtIndex:"), i)
            name = from_nsstr(objc.objc_msgSend(dev, sel("localizedName")))
            model = from_nsstr(objc.objc_msgSend(dev, sel("modelID")))
            dev_type = from_nsstr(objc.objc_msgSend(dev, sel("deviceType")))
            cameras.append((i, name, model, dev_type))
        return cameras
    except Exception:
        return []


def _mac_auto_indices():
    """Built-in camera first, other webcams next, iPhone/iPad/Continuity never."""
    cameras = list_avfoundation_cameras()
    if not cameras:
        return [0]

    builtin, others = [], []
    for i, name, model, dev_type in cameras:
        combined = f"{name} {model} {dev_type}".lower()
        if any(bad in combined for bad in ("iphone", "ipad", "continuity", "desk view")):
            continue
        if "builtin" in dev_type.lower() or "facetime" in combined or "built-in" in combined:
            builtin.append(i)
        else:
            others.append(i)
    return (builtin + others) or [0]


# --- Per-OS policy ---
def _backends():
    """OpenCV capture backends to try, in order, for this OS."""
    if IS_MAC:
        return [("AVFoundation", cv2.CAP_AVFOUNDATION), ("기본", cv2.CAP_ANY)]
    if IS_WINDOWS:
        return [
            ("DirectShow", cv2.CAP_DSHOW),
            ("MediaFoundation", cv2.CAP_MSMF),
            ("기본", cv2.CAP_ANY),
        ]
    return [("V4L2", cv2.CAP_V4L2), ("기본", cv2.CAP_ANY)]


def _auto_indices():
    if IS_MAC:
        return _mac_auto_indices()
    return list(range(WINDOWS_PROBE_INDICES if IS_WINDOWS else LINUX_PROBE_INDICES))


def candidate_indices(configured, last_working=None):
    """Camera indices to try, in order."""
    if configured is not None:
        print(f"config.json 설정 카메라 사용: index={configured}")
        if IS_MAC:
            # Strict, so an iPhone Continuity camera is never picked by accident.
            indices = [configured]
        else:
            indices = [configured] + [i for i in _auto_indices() if i != configured]
    else:
        indices = _auto_indices()
    if last_working in indices:
        indices.remove(last_working)
        indices.insert(0, last_working)
    return indices


def _print_camera_list():
    cameras = list_avfoundation_cameras()
    if cameras:
        print("감지된 카메라 목록:")
    for i, name, _model, dev_type in cameras:
        print(f"  - index {i}: {name} ({dev_type})")


def _print_failure_help(indices):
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
    elif IS_MAC:
        print(
            "  - 시스템 설정 > 개인정보 보호 및 보안 > 카메라 에서 "
            "실행한 터미널/IDE의 권한을 켜 주세요."
        )


# --- Opening ---
def _try_open(idx, backend, keep_going):
    """Open camera `idx` with `backend` and wait for a real frame; return the capture or None."""
    cap = cv2.VideoCapture(idx, backend)
    if not cap.isOpened():
        cap.release()
        return None

    if IS_WINDOWS:
        # Every set() on Windows rebuilds the capture graph (~1s each), and
        # webcams already default to 640x480@30fps — only change what differs.
        if (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) != (FRAME_W, FRAME_H):
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_W)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_H)
    else:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_W)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_H)
        cap.set(cv2.CAP_PROP_FPS, 30)

    # Give the sensor time to deliver its first frame
    for _ in range(WARMUP_TRIES):
        if not keep_going():
            break
        ret, frame = cap.read()
        if ret and frame is not None and frame.size > 0:
            return cap
        time.sleep(0.05)

    cap.release()
    return None


def open_camera(configured=None, last_working=None, keep_going=lambda: True):
    """Open the first working camera. Returns (capture, index) or (None, None).

    `keep_going` is polled between attempts so a stopping thread can bail out.
    """
    if IS_MAC:
        _print_camera_list()

    indices = candidate_indices(configured, last_working)
    for idx in indices:
        for backend_name, backend in _backends():
            if not keep_going():
                return None, None
            cap = _try_open(idx, backend, keep_going)
            if cap is None:
                continue
            print(
                f"카메라 초기화 성공 (index={idx}, {backend_name}): "
                f"{cap.get(cv2.CAP_PROP_FRAME_WIDTH):.0f}x{cap.get(cv2.CAP_PROP_FRAME_HEIGHT):.0f}"
            )
            return cap, idx

    _print_failure_help(indices)
    return None, None
