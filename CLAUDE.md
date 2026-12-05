# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

ConMusic is a macOS desktop app that is a webcam hand-gesture music game: a Beat Saber-style Rhythm mode and a Free-DJ mode that mixes two WAV files in real time. It runs a PySide6 GUI, a capture/inference thread using MediaPipe HandLandmarker, and a sounddevice audio-callback thread in parallel. The README is in Korean; this file captures what is not obvious from reading source.

## Running

- **Preferred**: `./run_app.sh` — activates `.venv/` (the venv that is actually checked in) and launches `python scr/swtask.py`.
- `./run.sh` activates `venv/` (a different path) and self-heals missing deps; use it only if a `venv/` directory exists.
- Manual: `source .venv/bin/activate && python scr/swtask.py`
- Python 3.11 is required. Deps in [requirements.txt](requirements.txt).
- Needs a working webcam and macOS camera permission for the terminal/IDE launching the process.

There is no test suite, linter, or build step. `game.py` and `chart.py` have no Qt/camera dependencies and can be exercised from a plain script.

## Architecture

Five modules under [scr/](scr/):

- [scr/swtask.py](scr/swtask.py): entry point only — constructs `QApplication` + `MainWindow` with macOS focus workarounds.
- [scr/core.py](scr/core.py): the engine. Audio streams (Free-DJ loop mixer and Rhythm one-shot player), song clock, callback-mixed SFX, hand assignment, and `VideoThread(QThread)` for camera + MediaPipe.
- [scr/chart.py](scr/chart.py): numpy/scipy beat analysis (spectral-flux onsets → autocorrelation tempo → Ellis DP beat tracker → local linear smoothing) and note-chart generation per difficulty. Analysis is cached in `.chart_cache/` (gitignored).
- [scr/game.py](scr/game.py): pure-Python game rules, no Qt — `RhythmGame` (judging, score, combo, groove, timing stats) and `MissionManager` (Free-DJ missions). Testable without a camera.
- [scr/ui.py](scr/ui.py): all Qt widgets. `MainWindow` is a three-page `QStackedWidget` (mode/song picker → monitor → result). `StageWidget` paints the camera frame plus notes/effects/HUD; `LoaderThread` decodes WAVs and builds charts off the UI thread.

### Modes

- **Rhythm** (1 song): notes are generated from detected beats. Tap notes = touch with index fingertip; slash notes = swipe through in the arrow direction. Judging windows/approach time/radius live in `chart.DIFFICULTIES`. Speed is fixed at 1.0x so the chart stays in sync. Track 1 is the clean song, track 2 a low-passed copy; `groove` cross-fades them (misses make the music sound muffled).
- **Free DJ** (2 songs): the original gesture mixer, now a timed stage (`dj_stage_seconds`) with hold-to-clear missions.

### Concurrency model

Three threads touch shared state:

1. **Qt main thread** — UI, 100ms HUD timer (`refresh_status`), and in Rhythm mode a 16ms `frame_timer` that expires missed notes, updates the mix, and repaints the stage.
2. **`VideoThread`** — camera capture + MediaPipe inference. DJ mode: writes smoothed gesture values into module-level globals and draws an OpenCV overlay. Rhythm mode: emits `hands_ready` with normalized landmarks and the capture `time.monotonic()`; all drawing happens in `StageWidget`.
3. **sounddevice callback thread** — reads volume/speed globals, mixes SFX voices, and (Rhythm) publishes the song clock.

A `threading.Lock` in [scr/core.py](scr/core.py) guards `current_speed1/2`, `current_volume1/2`, hand counts, the song clock and the SFX voice list. When modifying gesture→audio behavior, respect this lock and the smoothing constants (`alpha_speed=0.1`, `alpha_volume=0.6`) — both are tuned to avoid audible jitter. Volumes are additionally ramped per audio block.

### Timing (Rhythm mode)

- `core.song_time_at(t_mono)` maps a monotonic timestamp to the song position the player *hears*, using the callback's DAC-time delay. Notes are drawn at `core.song_time()`; hits are judged at `song_time_at(capture_time) - input_offset_ms`.
- `input_offset_ms` compensates camera exposure/processing latency. Players can nudge it with ←/→ during play, and the result page offers to apply the median timing error automatically.

### Gesture → audio mapping (Free DJ)

- Left hand thumb↔index distance (relative to palm size) → track 1 volume (0–2.0).
- Right hand thumb↔index distance → track 2 volume (0–2.0).
- Inter-hand distance → playback speed (0.5x–2.0x), applied via linear interpolation inside the audio callback. Needs both hands; with one hand the speed glides back to 1.0x.
- Two hands are split by screen side (mirrored frame); a single hand uses MediaPipe handedness (`swap_handedness` in config flips it).

### config.json keys

`camera_index`, `swap_handedness`, `input_offset_ms`, `rhythm_stage_seconds` (0 = full song), `dj_stage_seconds`. All optional.

### Platform assumptions

- Camera is opened with `cv2.CAP_AVFOUNDATION`; the built-in camera is preferred and Continuity/iPhone cameras are skipped unless `camera_index` is set — macOS-specific.
- Songs with different sample rates are resampled to match in Free DJ mode.
- The MediaPipe model [scr/hand_landmarker.task](scr/hand_landmarker.task) is loaded by absolute path relative to `core.py`; keep it alongside `core.py`.

## Sample assets

[music/](music/) holds ~8 pre-loaded WAV files for manual testing. They are large (~245MB total) and are sample content, not code.
