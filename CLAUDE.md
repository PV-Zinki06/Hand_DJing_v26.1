# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

ConMusic is a macOS desktop app that mixes two WAV files in real time using webcam hand gestures. It runs a PySide6 GUI, a capture/inference thread using MediaPipe HandLandmarker, and a sounddevice audio-callback thread in parallel. The README is in Korean; this file captures what is not obvious from reading source.

## Running

- **Preferred**: `./run_app.sh` — activates `.venv/` (the venv that is actually checked in) and launches `python scr/swtask.py`.
- `./run.sh` activates `venv/` (a different path) and self-heals missing deps; use it only if a `venv/` directory exists.
- Manual: `source .venv/bin/activate && python scr/swtask.py`
- Python 3.11 is required. Deps in [requirements.txt](requirements.txt).
- Needs a working webcam and macOS camera permission for the terminal/IDE launching the process.

There is no test suite, linter, or build step.

## Architecture

Three modules under [scr/](scr/):

- [scr/swtask.py](scr/swtask.py): entry point only — constructs `QApplication` + `MainWindow` with macOS focus workarounds.
- [scr/core.py](scr/core.py): the engine. Owns the audio pipeline and the `VideoThread(QThread)` that runs MediaPipe inference and emits frames to the UI.
- [scr/ui.py](scr/ui.py): all Qt widgets. `MainWindow` is a two-page `QStackedWidget` (file selection → live monitor) with custom `CircularGauge` / `LinearGauge` widgets.

### Concurrency model

Three threads touch shared state:

1. **Qt main thread** — UI, event loop, 400ms timer polling `core.get_audio_state()` to update gauges.
2. **`VideoThread`** — camera capture + MediaPipe inference; writes smoothed gesture values into module-level globals in `core.py` and emits a `QImage` signal per frame.
3. **sounddevice callback thread** — reads those globals to mix and resample audio on the fly.

A `threading.Lock` in [scr/core.py](scr/core.py) guards `current_speed1/2` and `current_volume1/2`. When modifying gesture→audio behavior, respect this lock and the smoothing constants (`alpha_speed=0.1`, `alpha_volume=0.6`) — both are tuned to avoid audible jitter.

### Gesture → audio mapping

- Left hand thumb↔index distance → left channel volume (0–2.0, with adaptive max tracking).
- Right hand thumb↔index distance → right channel volume (0–2.0).
- Inter-hand distance → playback speed (0.5x–2.0x), applied via linear interpolation inside the audio callback.

### Platform assumptions

- Camera is opened with `cv2.CAP_AVFOUNDATION` and tries index 1 before 0 — macOS-specific, will not work unchanged on Linux/Windows.
- Both input WAVs must share a sample rate; the file-selection page validates this before the Start button enables the monitor page.
- The MediaPipe model [scr/hand_landmarker.task](scr/hand_landmarker.task) is loaded by relative path from `VideoThread`; keep it alongside `core.py`.

## Sample assets

[music/](music/) holds ~8 pre-loaded WAV files for manual testing. They are large (~245MB total) and are sample content, not code.
