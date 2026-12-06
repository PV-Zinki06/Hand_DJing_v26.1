# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Overview

ConMusic is a webcam hand-gesture music game for **macOS and Windows**: a Beat Saber-style Rhythm mode and a Free-DJ mode that mixes two WAV files in real time. It runs a PySide6 GUI, a capture/inference thread using MediaPipe HandLandmarker, and a sounddevice audio-callback thread in parallel. The README and user-facing strings are in Korean. Internals are documented in [docs/architecture.md](docs/architecture.md).

## Running

- macOS: `./run.sh`. Windows: double-click `run.bat`, which calls `run.ps1`. Both scripts create `.venv/` with Python 3.11 if it's missing, install `requirements.txt` if imports fail, then run `scr/main.py`.
- Manual: `source .venv/bin/activate && python scr/main.py` (Windows: `.venv\Scripts\python.exe scr\main.py`).
- Python 3.11 is required. `requirements.txt` lists only direct deps, and the same file works on both OSes.
- Needs a working webcam and camera permission for the launching terminal/IDE.

There is no test suite, linter, or build step. `chart.py`, `game.py` and `audio.py` have no Qt/camera dependencies. The UI can be exercised headlessly with `QT_QPA_PLATFORM=offscreen` if `sounddevice.OutputStream` and `VideoThread.start` are stubbed.

## Architecture

Modules under [scr/](scr/) (flat; `main.py` is run as a script, so imports are top-level like `import audio`):

- [main.py](scr/main.py): entry point. Creates `QApplication` and `MainWindow`.
- [config.py](scr/config.py): project paths, `IS_MAC`/`IS_WINDOWS`, `load_config()` (with `DEFAULTS` merged in), `save_config_value()`.
- [audio.py](scr/audio.py): WAV load/resample/muffle, Free-DJ loop stream, Rhythm one-shot stream, song clock, SFX mixed in the callback. All cross-thread state sits in `_mix`/`_clock`/`_sfx_voices` behind `audio.lock`. Access it only through the module functions.
- [camera.py](scr/camera.py): all OS-specific camera logic (backend order, index probing, macOS Continuity-camera exclusion via the ObjC runtime).
- [vision.py](scr/vision.py): `VideoThread(QThread)`, `assign_hands`, DJ gesture math (`pinch_volume`, `spread_speed`) and EMA smoothing.
- [overlay.py](scr/overlay.py): DJ-mode OpenCV neon overlay and the PERFECT flash.
- [chart.py](scr/chart.py): numpy/scipy beat analysis (spectral-flux onsets → autocorrelation tempo → Ellis DP beat tracker → local linear smoothing) and note-chart generation per difficulty. Cached in `.chart_cache/`. Bump `CACHE_VERSION` when analysis changes.
- [game.py](scr/game.py): pure-Python `RhythmGame` (judging, score, combo, groove, timing stats) and `MissionManager` (Free-DJ missions).
- [loader.py](scr/loader.py): `LoaderThread` and the rhythm/DJ load functions, plus lead-in and note-window constants.
- [theme.py](scr/theme.py) / [widgets.py](scr/widgets.py) / [stage.py](scr/stage.py) / [ui.py](scr/ui.py): Qt UI. `MainWindow` is a three-page `QStackedWidget` (picker → monitor → result). `StageWidget` paints the camera frame plus notes/effects/HUD.

### Concurrency model

1. **Qt main thread**: UI and the 100ms HUD timer (`refresh_status`). In Rhythm mode, a 16ms `frame_timer` also expires missed notes, updates the mix and repaints the stage.
2. **`VideoThread`**: camera + MediaPipe. In DJ mode it calls `audio.set_gestures()` and draws the overlay. In Rhythm mode it emits `hands_ready` with normalized landmarks and the capture `time.monotonic()`.
3. **sounddevice callback**: reads `_mix`, mixes SFX, and publishes the song clock in Rhythm mode.

The smoothing constants `ALPHA_SPEED=0.1` and `ALPHA_VOLUME=0.6` in `vision.py` are tuned so the audio doesn't jitter audibly. Volumes are also ramped within each audio block.

### Timing (Rhythm mode)

`audio.song_time_at(t_mono)` maps a monotonic timestamp to the song position the player *hears*, using the callback's DAC-time delay. Notes are drawn at `audio.song_time()`. Hits are judged at `song_time_at(capture_time) - input_offset_ms`. Players can nudge the offset with ←/→, and the result page offers to apply the median timing error.

### Platform notes

- Branch on `config.IS_MAC` / `config.IS_WINDOWS`, and keep camera differences inside `camera.py`.
- The MediaPipe model is passed as bytes (`model_asset_buffer`) because MediaPipe's loader can't open non-ASCII paths on Windows. Keep [scr/hand_landmarker.task](scr/hand_landmarker.task) in `scr/`.
- `theme.UI_FONT` is Malgun Gothic on Windows and Apple SD Gothic Neo elsewhere.
- `run.ps1` is UTF-8 with BOM, which Windows PowerShell 5 needs to read the Korean text. Keep the BOM.

### config.json keys

`camera_index`, `swap_handedness`, `input_offset_ms`, `rhythm_stage_seconds` (0 = full song, otherwise snapped to the nearest bar line), `dj_stage_seconds`, `difficulty_songs` (Rhythm picker: `{"easy": [song names without extension], ...}`; a missing or empty difficulty shows every song). All optional. Defaults are in `config.DEFAULTS`.

## Sample assets

[music/](music/) holds pre-loaded WAV files for manual testing. They are large (~245MB) and are sample content, not code.
