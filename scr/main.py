"""
ConMusic entry point: `python scr/main.py`

Module map:
  config.py   paths, OS flags, config.json
  audio.py    WAV loading, DJ/Rhythm output streams, song clock, SFX
  camera.py   per-OS camera discovery/opening
  vision.py   VideoThread (capture + MediaPipe), DJ gesture mapping
  overlay.py  DJ-mode OpenCV neon overlay
  chart.py    beat analysis + note chart generation (no Qt)
  game.py     rhythm judging + DJ missions (no Qt)
  loader.py   background song loading
  theme.py / widgets.py / stage.py / ui.py   Qt UI
"""

import sys

from PySide6 import QtWidgets

from ui import MainWindow


def main():
    # Windows consoles default to a legacy code page; never crash on printing Korean/emoji.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass

    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow()
    win.show()
    # macOS: a window launched from a terminal opens behind it without these
    win.raise_()
    win.activateWindow()
    print("GUI 창이 열렸습니다!")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
