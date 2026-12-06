"""
ConMusic Chart Generator - beat analysis + note chart generation for Rhythm mode.

Pure numpy/scipy (no librosa):
- onset envelope via log-magnitude spectral flux
- global tempo via autocorrelation with a log-gaussian prior around 115 BPM
- beat positions via dynamic programming (Ellis 2007), so beats follow the
  music instead of drifting on a fixed grid
- downbeat phase from low-frequency (kick) flux

Analysis results are cached per song in `<project>/.chart_cache/` because a
3-minute track takes ~1s to analyze.
"""

import json
import os

import numpy as np
from scipy import signal

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE_DIR = os.path.join(PROJECT_ROOT, ".chart_cache")
CACHE_VERSION = 3

ANALYSIS_SR = 11025
N_FFT = 1024
HOP = 256


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------
def _stft_mag(x):
    pad = N_FFT // 2
    x = np.pad(x, (pad, pad))
    n_frames = 1 + (len(x) - N_FFT) // HOP
    frames = np.lib.stride_tricks.as_strided(
        x,
        shape=(n_frames, N_FFT),
        strides=(x.strides[0] * HOP, x.strides[0]),
        writeable=False,
    )
    win = np.hanning(N_FFT).astype(np.float32)
    return np.abs(np.fft.rfft(frames * win, axis=1)).astype(np.float32)


def _flux(mag):
    logm = np.log1p(100.0 * mag)
    d = np.diff(logm, axis=0, prepend=logm[:1])
    return np.maximum(d, 0.0).sum(axis=1)


def _normalize_env(env, frame_rate):
    # Remove slowly varying level (local mean over ~0.5s), keep positive part
    win = max(1, int(frame_rate * 0.5))
    local = np.convolve(env, np.ones(win) / win, mode="same")
    env = np.maximum(env - local, 0.0)
    std = env.std()
    return env / std if std > 0 else env


def _estimate_period(env, frame_rate, bpm_min=70.0, bpm_max=180.0, prior_bpm=115.0):
    env0 = env - env.mean()
    n = len(env0)
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spec = np.fft.rfft(env0, nfft)
    ac = np.fft.irfft(spec * np.conj(spec), nfft)[:n]

    lag_min = int(frame_rate * 60.0 / bpm_max)
    lag_max = int(frame_rate * 60.0 / bpm_min)
    lags = np.arange(lag_min, lag_max + 1)
    bpms = 60.0 * frame_rate / lags
    prior = np.exp(-0.5 * (np.log2(bpms / prior_bpm) / 0.9) ** 2)
    score = ac[lags] * prior
    i = int(np.argmax(score))

    # Parabolic interpolation for sub-frame period
    lag = float(lags[i])
    if 0 < i < len(score) - 1:
        a, b, c = score[i - 1], score[i], score[i + 1]
        denom = a - 2 * b + c
        if denom != 0:
            lag += 0.5 * (a - c) / denom
    return lag


def _track_beats(env, period, tightness=100.0):
    """Ellis-style DP beat tracker. Returns beat frame indices."""
    n = len(env)
    score = env.astype(np.float64).copy()
    backlink = np.full(n, -1, dtype=np.int64)

    lo = int(round(period * 0.5))
    hi = int(round(period * 2.0))
    offsets = np.arange(-hi, -lo + 1)  # negative offsets to previous beat
    penalty = -tightness * np.log(-offsets / period) ** 2

    for t in range(n):
        prev = t + offsets
        ok = prev >= 0
        if not ok.any():
            continue
        cand = score[prev[ok]] + penalty[ok]
        j = int(np.argmax(cand))
        if cand[j] > 0:
            score[t] += cand[j]
            backlink[t] = prev[ok][j]

    # Start backtrack at the best-scoring frame within the last period
    tail = max(0, n - int(period))
    t = tail + int(np.argmax(score[tail:]))
    beats = []
    while t >= 0:
        beats.append(t)
        t = backlink[t]
    return np.array(beats[::-1], dtype=np.int64)


def _regularize_beats(times, half_window=4):
    """Smooth frame-quantized beat times with a local linear fit.

    Pop music has near-constant tempo, so each beat is re-estimated from a
    straight line through its neighbors (within one contiguous segment).
    Cuts timing jitter from ~20-30ms to a few ms.
    """
    times = np.asarray(times, dtype=np.float64)
    if len(times) < 4:
        return times
    ibi = np.diff(times)
    med = np.median(ibi)
    breaks = np.where((ibi < 0.8 * med) | (ibi > 1.2 * med))[0] + 1
    out = times.copy()
    for seg in np.split(np.arange(len(times)), breaks):
        if len(seg) < 4:
            continue
        for j, i in enumerate(seg):
            lo, hi = max(0, j - half_window), min(len(seg), j + half_window + 1)
            idx = seg[lo:hi]
            k = idx.astype(np.float64)
            slope, icpt = np.polyfit(k, times[idx], 1)
            out[i] = slope * i + icpt
    return out


def analyze(audio, sr):
    """Analyze a mono float32 track. Returns a JSON-serializable dict."""
    x = np.asarray(audio, dtype=np.float32).reshape(-1)
    g = np.gcd(int(sr), ANALYSIS_SR)
    x = signal.resample_poly(x, ANALYSIS_SR // g, int(sr) // g).astype(np.float32)
    frame_rate = ANALYSIS_SR / HOP

    mag = _stft_mag(x)
    env = _normalize_env(_flux(mag), frame_rate)
    low_bin = int(150.0 * N_FFT / ANALYSIS_SR) + 1
    low_env = _normalize_env(_flux(mag[:, :low_bin]), frame_rate)
    rms = np.sqrt((mag ** 2).mean(axis=1))

    period = _estimate_period(env, frame_rate)
    beat_frames = _track_beats(env, period)

    # Drop leading/trailing beats in near-silence
    loud = rms > (0.15 * np.median(rms[rms > 0]) if (rms > 0).any() else 0)
    beat_frames = beat_frames[loud[np.clip(beat_frames, 0, len(loud) - 1)]]

    def env_at(e, frames):
        # max in a small neighborhood (onsets are rarely exactly on the frame)
        out = []
        for f in frames:
            a, b = max(0, f - 2), min(len(e), f + 3)
            out.append(float(e[a:b].max()) if b > a else 0.0)
        return np.array(out)

    strength = env_at(env, beat_frames)
    low_strength = env_at(low_env, beat_frames)
    rms_at = rms[np.clip(beat_frames, 0, len(rms) - 1)]

    # Downbeat phase: which of 4 positions carries the most kick energy
    phase_scores = [low_strength[p::4].sum() for p in range(4)]
    downbeat_phase = int(np.argmax(phase_scores)) if len(beat_frames) >= 8 else 0

    # Strong off-beat onsets (between consecutive beats) for Hard charts
    offbeats = []
    for a, b in zip(beat_frames[:-1], beat_frames[1:]):
        mid = (a + b) // 2
        offbeats.append(float(env_at(env, [mid])[0]))

    beat_times = _regularize_beats(beat_frames * HOP / ANALYSIS_SR)
    rms_norm = rms_at / (rms_at.max() if len(rms_at) and rms_at.max() > 0 else 1.0)
    return {
        "version": CACHE_VERSION,
        "bpm": round(60.0 * frame_rate / period, 2),
        "duration": len(x) / ANALYSIS_SR,
        "beats": [round(float(t), 4) for t in beat_times],
        "strength": [round(float(s), 3) for s in strength],
        "low_strength": [round(float(s), 3) for s in low_strength],
        "loudness": [round(float(r), 3) for r in rms_norm],
        "offbeat_strength": [round(s, 3) for s in offbeats],
        "downbeat_phase": downbeat_phase,
    }


def _cache_path(path):
    st = os.stat(path)
    base = os.path.splitext(os.path.basename(path))[0]
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in base)
    return os.path.join(CACHE_DIR, f"{safe}_{st.st_size}_{int(st.st_mtime)}.json")


def load_or_analyze(path, audio, sr):
    """Return cached analysis for `path`, computing and caching it if needed."""
    try:
        cp = _cache_path(path)
        if os.path.exists(cp):
            with open(cp, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("version") == CACHE_VERSION:
                return data
    except Exception:
        cp = None

    data = analyze(audio, sr)
    if cp:
        try:
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(cp, "w", encoding="utf-8") as f:
                json.dump(data, f)
        except Exception as e:
            print(f"채보 캐시 저장 실패: {e}")
    return data


def bar_starts(analysis):
    """Times (s) of every bar's first beat (downbeat), assuming 4/4."""
    beats = analysis.get("beats", [])
    phase = int(analysis.get("downbeat_phase", 0))
    return [t for i, t in enumerate(beats) if (i - phase) % 4 == 0]


def snap_stage_end(analysis, target, duration, min_end=8.0):
    """Move a stage end time to the nearest bar line so the song stops on a phrase.

    Picks the downbeat closest to `target` (on a tie, the earlier one), only
    among bars that fit inside the song and leave at least `min_end` seconds
    of play. Falls back to `target` when no bar qualifies.
    """
    bars = [t for t in bar_starts(analysis) if min_end <= t <= duration]
    if not bars:
        return target
    return min(bars, key=lambda t: (abs(t - target), t))


# ---------------------------------------------------------------------------
# Chart generation
# ---------------------------------------------------------------------------
DIFFICULTIES = {
    # approach: seconds a note is visible before its hit time
    # windows: (perfect, great, good) in seconds, +/-
    # step: place a note every N beats; offbeat: allow strong 8th-note offbeats
    "easy": {
        "label": "쉬움", "approach": 1.5, "windows": (0.09, 0.15, 0.23),
        "step": 2, "slash_ratio": 0.0, "offbeat": False, "min_gap": 0.6,
        "strict_hands": False, "radius": 0.11, "allow_hover": True,
    },
    "normal": {
        "label": "보통", "approach": 1.15, "windows": (0.065, 0.12, 0.18),
        "step": 1, "slash_ratio": 0.3, "offbeat": False, "min_gap": 0.4,
        "strict_hands": False, "radius": 0.095,
    },
    "hard": {
        "label": "어려움", "approach": 0.9, "windows": (0.05, 0.095, 0.145),
        "step": 1, "slash_ratio": 0.5, "offbeat": True, "min_gap": 0.28,
        "strict_hands": True, "radius": 0.085,
    },
}

# Normalized frame coordinates (camera is mirrored, so x<0.5 is the player's left)
LEFT_SLOTS = [(0.22, 0.32), (0.32, 0.52), (0.18, 0.62), (0.38, 0.30), (0.27, 0.45)]
RIGHT_SLOTS = [(1.0 - x, y) for x, y in LEFT_SLOTS]
DIRECTIONS = ["down", "up", "left", "right"]


def generate_notes(analysis, difficulty="normal", start=2.0, end=None, seed=0):
    """Build a note list from beat analysis.

    Each note: {"t", "hand" ("left"/"right"), "kind" ("tap"/"slash"),
                "x", "y", "dir" (slash only), "duo" (bool)}
    """
    cfg = DIFFICULTIES[difficulty]
    rng = np.random.default_rng(seed)
    beats = analysis["beats"]
    strength = analysis["strength"]
    loudness = analysis["loudness"]
    offs = analysis["offbeat_strength"]
    phase = analysis["downbeat_phase"]
    if end is None:
        end = analysis["duration"] - 1.0

    if not beats:
        return []

    median_strength = float(np.median(strength)) if strength else 0.0
    off_thresh = float(np.percentile(strength, 70)) if strength else 0.0

    # Candidate hit times: (time, beat_index, is_offbeat)
    cands = []
    for i, t in enumerate(beats):
        if t < start or t > end:
            continue
        if loudness[i] < 0.12:
            continue  # quiet passage, let the player breathe
        rel = (i - phase) % 4
        if cfg["step"] == 2 and rel not in (0, 2):
            continue
        cands.append((t, i, False))
        if cfg["offbeat"] and i < len(offs) and offs[i] > off_thresh and i + 1 < len(beats):
            cands.append(((t + beats[i + 1]) / 2.0, i, True))

    notes = []
    last_t = {"left": -9.0, "right": -9.0}
    last_slot = {"left": -1, "right": -1}
    next_dir = {"left": 0, "right": 0}
    hand = "left"

    for t, i, is_off in cands:
        rel = (i - phase) % 4
        bar = (i - phase) // 4
        is_downbeat = rel == 0 and not is_off
        duo = is_downbeat and bar % 4 == 0 and strength[i] >= median_strength

        hands = ["left", "right"] if duo else [hand]
        if not duo:
            # Keep same-hand notes playable; otherwise alternate with some variety
            other = "right" if hand == "left" else "left"
            if t - last_t[hand] < cfg["min_gap"] or rng.random() < 0.75:
                if t - last_t[other] >= cfg["min_gap"]:
                    hands = [other]
            if t - last_t[hands[0]] < cfg["min_gap"]:
                continue

        if duo and any(t - last_t[h] < cfg["min_gap"] for h in hands):
            continue

        for h in hands:
            slots = LEFT_SLOTS if h == "left" else RIGHT_SLOTS
            choices = [k for k in range(len(slots)) if k != last_slot[h]]
            k = int(rng.choice(choices))
            x, y = slots[k]
            x += float(rng.uniform(-0.025, 0.025))
            y += float(rng.uniform(-0.025, 0.025))
            note = {"t": round(float(t), 4), "hand": h, "kind": "tap",
                    "x": round(x, 4), "y": round(y, 4), "duo": duo}
            if not duo and not is_off and rng.random() < cfg["slash_ratio"]:
                note["kind"] = "slash"
                # Beat Saber-like alternating down/up, occasional outward swipe
                if rng.random() < 0.2:
                    note["dir"] = "left" if h == "left" else "right"
                else:
                    note["dir"] = ("down", "up")[next_dir[h] % 2]
                    next_dir[h] += 1
            notes.append(note)
            last_t[h] = t
            last_slot[h] = k
        hand = hands[-1]

    return notes
