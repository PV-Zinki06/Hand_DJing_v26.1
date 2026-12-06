"""
Project paths, platform flags and config.json access.

Everything that depends on where the project lives on disk or which OS we
run on is resolved here, so other modules never build paths themselves.
"""

import json
import os
import sys

# --- Paths ---
SCR_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCR_DIR)
CONFIG_PATH = os.path.join(PROJECT_ROOT, "config.json")
MUSIC_DIR = os.path.join(PROJECT_ROOT, "music")
ASSETS_DIR = os.path.join(PROJECT_ROOT, "assets")
CACHE_DIR = os.path.join(PROJECT_ROOT, ".chart_cache")
MODEL_PATH = os.path.join(SCR_DIR, "hand_landmarker.task")

# --- Platform ---
IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform.startswith("win")

# --- config.json ---
DEFAULTS = {
    "camera_index": None,         # None = auto-select
    "swap_handedness": False,
    "input_offset_ms": 0,
    "rhythm_stage_seconds": 90,   # 0 = full song
    "dj_stage_seconds": 90,
    # Rhythm mode: song names (file name without extension) shown per difficulty,
    # e.g. {"easy": ["NMIXX - DASH"], ...}. A difficulty that is missing or
    # empty shows every song. Free-DJ mode always shows every song.
    "difficulty_songs": {},
}


def _read_file():
    """Raw contents of config.json ({} if missing or unreadable)."""
    if not os.path.exists(CONFIG_PATH):
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception as e:
        print(f"config.json 읽기 실패 ({e}) — 기본 설정을 사용합니다.")
        return {}


def load_config():
    """Settings with defaults filled in for missing keys."""
    return {**DEFAULTS, **_read_file()}


def camera_index(cfg):
    """`camera_index` from config if it is a valid non-negative int, else None."""
    idx = cfg.get("camera_index")
    if isinstance(idx, int) and not isinstance(idx, bool) and idx >= 0:
        return idx
    return None


def save_config_value(key, value):
    """Update one key in config.json, keeping the rest as written."""
    cfg = _read_file()
    cfg[key] = value
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
        return True
    except Exception as e:
        print(f"config.json 저장 실패: {e}")
        return False
