"""
Audio engine: WAV loading, the two playback streams, the song clock and SFX.

- Free-DJ stream: loops two tracks; speed/volumes come from hand gestures.
- Rhythm stream: plays one song once at 1.0x, cross-fading a clean and a
  low-passed ("muffled") copy, and publishes a song clock that reports what
  the player is *hearing* right now (DAC latency included).
- SFX: short synthesized blips mixed directly in the audio callback, so they
  are not delayed by a second output stream.

Thread model: the sounddevice callback runs on its own thread. Everything it
shares with the UI / video threads lives in `_mix`, `_clock` and `_sfx_voices`
and is guarded by `lock`.
"""

import threading
import time

import numpy as np
import scipy.io.wavfile as wav
import sounddevice as sd
import soundfile as sf
from scipy import signal

MAX_VOLUME = 2.0
MIN_SPEED, MAX_SPEED = 0.05, 2.0
MAX_SFX_VOICES = 8

# Formats the song picker lists. WAV is read by scipy, the rest by soundfile.
SONG_EXTENSIONS = (".wav", ".mp3", ".flac", ".ogg")
# Long files (e.g. 1-hour loops) are cut here so decoding stays fast and
# memory stays small: a stage is at most a few minutes anyway.
MAX_SONG_SECONDS = 600

lock = threading.Lock()

# Values the audio callback reads every block. DJ mode: written by the video
# thread from gestures. Rhythm mode: volumes are the clean/muffled mix set by
# the UI, `hands` is only shown in the HUD.
_mix = {"speed": 1.0, "volume1": 1.0, "volume2": 1.0, "hands": 0}

# Rhythm mode: song position `pos_sec` reaches the speakers at monotonic `heard_at`.
_clock = {"pos_sec": 0.0, "heard_at": 0.0, "valid": False, "finished": False}

_sfx_bank = {}
_sfx_voices = []   # [[buffer, offset], ...]
_stream = None


# ---------------------------------------------------------------------------
# Loading / processing
# ---------------------------------------------------------------------------
def load_mono(path):
    """Load a song file as (sample_rate, float32 array of shape (n, 1)) in [-1, 1].

    WAV goes through scipy as before; MP3/FLAC/OGG through soundfile
    (libsndfile ships in the wheel on macOS and Windows, no ffmpeg needed).
    """
    if path.lower().endswith(".wav"):
        sr, data = wav.read(path)
        if np.issubdtype(data.dtype, np.integer):
            data = data.astype(np.float32) / np.iinfo(data.dtype).max
        else:
            data = data.astype(np.float32)
    else:
        sr = sf.info(path).samplerate
        data, sr = sf.read(path, frames=int(sr * MAX_SONG_SECONDS), dtype="float32", always_2d=True)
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


# ---------------------------------------------------------------------------
# Sound effects
# ---------------------------------------------------------------------------
def _make_sfx(out_sr):
    def tone(freqs, dur, decay, amp):
        t = np.arange(int(out_sr * dur)) / out_sr
        env = np.exp(-t / decay)
        attack = int(out_sr * 0.002)
        env[:attack] *= np.linspace(0, 1, attack)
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
        if len(_sfx_voices) < MAX_SFX_VOICES:
            _sfx_voices.append([buf, 0])


def _mix_sfx(frames):
    """Pop the next `frames` samples of all active SFX voices (callback thread)."""
    with lock:
        if not _sfx_voices:
            return None
        out = np.zeros(frames, dtype=np.float32)
        alive = []
        for v in _sfx_voices:
            buf, off = v
            chunk = buf[off: off + frames]
            out[: len(chunk)] += chunk
            v[1] = off + frames
            if v[1] < len(buf):
                alive.append(v)
        _sfx_voices[:] = alive
    return out


# ---------------------------------------------------------------------------
# Output stream plumbing
# ---------------------------------------------------------------------------
def _dac_delay(time_info, fallback):
    """Seconds until the current block reaches the DAC (falls back to stream latency)."""
    try:
        d = float(time_info.outputBufferDacTime - time_info.currentTime)
        if 0.0 <= d < 0.5:
            return d
    except Exception:
        pass
    return fallback


def _ramp(prev, cur, frames):
    """Per-sample volume ramp across one block (avoids zipper noise)."""
    if prev == cur:
        return cur
    return np.linspace(prev, cur, frames, endpoint=False, dtype=np.float32)


def _stream_candidates(sr):
    """(device, samplerate, channels, blocksize) combinations to try, best first.

    Some devices (CoreAudio aggregate devices, Windows WASAPI/MME defaults)
    reject the song's sample rate or mono output, so fall back to the
    device's native format and then to every other output device.
    """
    candidates = [(None, sr, 1, 512), (None, sr, 2, 512)]
    try:
        out_dev = sd.query_devices(kind="output")
        dev_sr = int(round(out_dev["default_samplerate"]))
        dev_ch = max(1, min(2, int(out_dev["max_output_channels"])))
        candidates += [(None, dev_sr, dev_ch, 512), (None, dev_sr, dev_ch, 0)]
    except Exception:
        pass
    try:
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_output_channels", 0) > 0:
                d_sr = int(round(dev["default_samplerate"]))
                d_ch = max(1, min(2, int(dev["max_output_channels"])))
                candidates.append((idx, d_sr, d_ch, 0))
    except Exception:
        pass
    return list(dict.fromkeys(candidates))  # dedupe, keep order


def _open_output_stream(sr, make_callback):
    """Open and start an output stream. `make_callback(out_sr, holder)` builds the callback."""
    global _stream

    # Refresh PortAudio's device list so a default-device switch since the
    # last session doesn't leave stale device IDs.
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass

    last_err = None
    for dev, out_sr, ch, blocksize in _stream_candidates(sr):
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
                dtype="float32",
                latency="low",
                callback=make_callback(out_sr, holder),
            )
            holder["latency"] = float(stream.latency) if stream.latency else 0.05
            stream.start()
            _stream = stream
            return
        except sd.PortAudioError as e:
            last_err = e
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass

    raise last_err if last_err is not None else RuntimeError("No usable audio output device found.")


def stop_stream():
    """Stop and close the current stream (safe to call when none is open)."""
    global _stream
    if _stream is not None:
        _stream.stop()
        _stream.close()
        _stream = None
    with lock:
        _clock["valid"] = False
        _sfx_voices.clear()


# ---------------------------------------------------------------------------
# Free-DJ stream
# ---------------------------------------------------------------------------
def start_dj_stream(sr, audio1, audio2):
    """Loop two tracks with gesture-controlled speed/volume."""
    stop_stream()
    a1 = np.ascontiguousarray(audio1[:, 0])
    a2 = np.ascontiguousarray(audio2[:, 0])
    n1, n2 = len(a1), len(a2)

    def make_callback(out_sr, holder):
        sr_ratio = float(sr) / float(out_sr)
        prev = [1.0, 1.0]       # last block's volumes
        pos = [0.0, 0.0]        # fractional playback positions

        def callback(outdata, frames, time_info, status):
            with lock:
                step = max(_mix["speed"], 0.01) * sr_ratio
                v1, v2 = _mix["volume1"], _mix["volume2"]

            # Speed control = advancing the read position by `step` per output
            # sample, with linear interpolation between source samples.
            ramp = np.arange(frames) * step
            p1 = np.mod(pos[0] + ramp, n1)
            p2 = np.mod(pos[1] + ramp, n2)
            i1, i2 = p1.astype(np.int64), p2.astype(np.int64)
            f1, f2 = p1 - i1, p2 - i2
            b1 = (1 - f1) * a1[i1] + f1 * a1[(i1 + 1) % n1]
            b2 = (1 - f2) * a2[i2] + f2 * a2[(i2 + 1) % n2]

            mixed = b1 * _ramp(prev[0], v1, frames) + b2 * _ramp(prev[1], v2, frames)
            prev[0], prev[1] = v1, v2

            sfx = _mix_sfx(frames)
            if sfx is not None:
                mixed = mixed + sfx
            # Broadcasts mono to mono/stereo outdata
            outdata[:] = np.clip(mixed, -1.0, 1.0)[:, None]

            pos[0] = (p1[-1] + step) % n1
            pos[1] = (p2[-1] + step) % n2

        return callback

    _open_output_stream(sr, make_callback)


# ---------------------------------------------------------------------------
# Rhythm stream + song clock
# ---------------------------------------------------------------------------
def start_rhythm_stream(sr, clean, muffled, lead_in=3.0, stop_at=None, fade=3.0):
    """Play one song once at 1.0x, cross-fading clean/muffled copies.

    Volumes come from `set_mix()`. Playback starts `lead_in` seconds before
    song time 0 (silence) so the countdown and first notes can approach.
    The song fades out over `fade` seconds before `stop_at`.
    """
    stop_stream()
    a1 = np.ascontiguousarray(clean[:, 0])
    a2 = np.ascontiguousarray(muffled[:, 0])
    n = min(len(a1), len(a2))
    end = n - 2 if stop_at is None else min(n - 2, int(stop_at * sr))
    fade_len = max(1.0, fade * sr)
    state = {"pos": -lead_in * sr}
    with lock:
        _clock.update(pos_sec=-lead_in, heard_at=time.monotonic() + 0.1, valid=False, finished=False)
        _sfx_voices.clear()

    def make_callback(out_sr, holder):
        ratio = float(sr) / float(out_sr)
        prev = [1.0, 0.0]

        def callback(outdata, frames, time_info, status):
            with lock:
                v1, v2 = _mix["volume1"], _mix["volume2"]

            pos = state["pos"]
            idx = pos + np.arange(frames) * ratio
            fl = np.floor(idx)
            ii = np.clip(fl.astype(np.int64), 0, n - 2)
            fr = (idx - fl).astype(np.float32)
            b1 = (1 - fr) * a1[ii] + fr * a1[ii + 1]
            b2 = (1 - fr) * a2[ii] + fr * a2[ii + 1]
            # Silent during lead-in and after the end, fading out before it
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
                    _clock["finished"] = True

        return callback

    _open_output_stream(sr, make_callback)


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
        return _clock["finished"]


# ---------------------------------------------------------------------------
# Shared mix state
# ---------------------------------------------------------------------------
def set_mix(v1, v2):
    """Rhythm mode: set clean/muffled volumes (the callback ramps between blocks)."""
    with lock:
        _mix["volume1"] = float(v1)
        _mix["volume2"] = float(v2)


def set_gestures(speed, volume1, volume2, hands):
    """DJ mode: publish smoothed gesture values for the audio callback."""
    with lock:
        _mix["speed"] = float(np.clip(speed, MIN_SPEED, MAX_SPEED))
        _mix["volume1"] = float(np.clip(volume1, 0.0, MAX_VOLUME))
        _mix["volume2"] = float(np.clip(volume2, 0.0, MAX_VOLUME))
        _mix["hands"] = int(hands)


def set_hands(hands):
    """Number of hands currently visible (0/1/2), for the HUD."""
    with lock:
        _mix["hands"] = int(hands)


def reset_mix():
    """Neutral speed/volume before a new session."""
    with lock:
        _mix.update(speed=1.0, volume1=1.0, volume2=1.0, hands=0)


def get_mix():
    """Thread-safe snapshot: {"speed", "volume1", "volume2", "hands"}."""
    with lock:
        return dict(_mix)
