"""
Colors, fonts and the Qt stylesheet (neon-on-dark, kid-friendly).
"""

import os

from PySide6 import QtGui

from config import ASSETS_DIR, IS_WINDOWS

CYAN = "#00E5FF"
PINK = "#FF2A6D"
PURPLE = "#B28DFF"
GOLD = "#FFE066"
RED = "#FF5A5A"
STAGE_BG = "#0A0F1E"

HAND_COLORS = {"left": QtGui.QColor(CYAN), "right": QtGui.QColor(PINK)}
JUDGE_STYLE = {
    "perfect": ("PERFECT", QtGui.QColor(GOLD)),
    "great": ("GREAT", QtGui.QColor(CYAN)),
    "good": ("GOOD", QtGui.QColor(PURPLE)),
    "miss": ("MISS", QtGui.QColor(RED)),
}

# Korean UI font per OS (Qt falls back per glyph, but an explicit family keeps
# metrics consistent). Courier New ships with both macOS and Windows.
UI_FONT = "Malgun Gothic" if IS_WINDOWS else "Apple SD Gothic Neo"
MONO_FONT = "Courier New"

BG_PATH = os.path.join(ASSETS_DIR, "bg_space.svg").replace(os.sep, "/")


def font(size, bold=True, family=None):
    f = QtGui.QFont(family or UI_FONT)
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


def fmt_time(sec):
    sec = max(0, int(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def stylesheet():
    return _STYLESHEET % BG_PATH


_STYLESHEET = """
QMainWindow {
    background: #0B0F19;
    border-image: url('%s') 0 0 0 0 stretch stretch;
}
QWidget {
    font-family: -apple-system, "Apple SD Gothic Neo",
        "Malgun Gothic", "Segoe UI", sans-serif;
    color: #E2E8F0;
}
QLabel#BigTitle {
    font-size: 40px;
    font-weight: 900;
    color: #00E5FF;
    padding: 6px 0;
    letter-spacing: 4px;
}
QLabel#SubTitle {
    font-size: 18px;
    font-weight: 600;
    color: #8C9BAB;
    letter-spacing: 2px;
    padding-bottom: 4px;
}
QLabel#StatusLabel {
    font-size: 18px;
    font-weight: 700;
    color: #00E5FF;
    padding: 10px 18px;
    background: rgba(0, 229, 255, 0.1);
    border: 1px solid rgba(0, 229, 255, 0.3);
    border-radius: 12px;
    letter-spacing: 1px;
}
QLabel#PanelTitle {
    font-size: 18px;
    font-weight: 800;
    color: #B28DFF;
    letter-spacing: 2px;
    padding: 6px 4px 2px 4px;
}
QLabel#ScoreLabel, QLabel#ComboLabel {
    font-size: 22px;
    font-weight: 900;
    color: #FFFFFF;
    padding: 10px 14px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #D645FF, stop:1 #00E5FF);
    border-radius: 12px;
}
QLabel#MissionLabel {
    font-size: 16px;
    font-weight: 800;
    color: #A0ABC0;
    background: rgba(15, 15, 30, 0.8);
    padding: 14px;
    border-radius: 12px;
    border: 1px dashed #B28DFF;
}
QLabel#ResultScore {
    font-size: 34px;
    font-weight: 900;
    color: #00E5FF;
}
QLabel#ResultDetail {
    font-size: 20px;
    font-weight: 700;
    color: #A0ABC0;
    line-height: 1.6;
}
QLabel#ResultRank {
    font-size: 42px;
    font-weight: 900;
    color: #FF2A6D;
    background: rgba(255, 42, 109, 0.1);
    padding: 26px;
    border-radius: 20px;
    border: 2px solid #FF2A6D;
}
QPushButton#BtnRestart {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #00E5FF, stop:1 #B28DFF);
    color: #0A0A14;
    border: none;
    border-radius: 20px;
    padding: 18px 40px;
    font-size: 24px;
    font-weight: 900;
}
QPushButton#BtnRestart:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #33EEFF, stop:1 #C6A8FF);
}
QPushButton#ModeBtn {
    background: rgba(20, 20, 35, 0.6);
    border: 2px solid rgba(255, 255, 255, 0.08);
    border-radius: 18px;
    padding: 16px;
    font-size: 20px;
    font-weight: 800;
    color: #8C9BAB;
}
QPushButton#ModeBtn:hover {
    border: 2px solid #B28DFF;
}
QPushButton#ModeBtn:checked {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 rgba(0, 229, 255, 0.25), stop:1 rgba(178, 141, 255, 0.25));
    border: 2px solid #00E5FF;
    color: #FFFFFF;
}
QPushButton#DiffBtn {
    background: transparent;
    border: 2px solid rgba(178, 141, 255, 0.4);
    border-radius: 14px;
    padding: 8px 24px;
    font-size: 17px;
    font-weight: 800;
    color: #8C9BAB;
}
QPushButton#DiffBtn:checked {
    background: #B28DFF;
    border: 2px solid #B28DFF;
    color: #0A0A14;
}
QLabel#SpeedBig {
    font-size: 22px;
    font-weight: 900;
    color: #FF2A6D;
    padding: 18px;
    background: rgba(255, 42, 109, 0.1);
    border: 1px solid rgba(255, 42, 109, 0.3);
    border-radius: 16px;
    letter-spacing: 1px;
}
QLabel#EncourageLabel {
    font-size: 20px;
    font-weight: 700;
    color: #05D5FF;
    padding: 16px 22px;
    background: rgba(0, 0, 0, 0.4);
    border: 1px solid rgba(5, 213, 255, 0.3);
    border-radius: 12px;
}
QLabel#TipCard {
    font-size: 15px;
    font-weight: 500;
    color: #A0ABC0;
    padding: 16px 18px;
    background: rgba(15, 15, 30, 0.6);
    border: 1px solid rgba(255, 255, 255, 0.1);
    border-radius: 12px;
}
SongCard {
    background: rgba(20, 20, 35, 0.6);
    border: 2px solid rgba(255, 255, 255, 0.05);
    border-radius: 16px;
    font-size: 16px;
    font-weight: 700;
    color: #8C9BAB;
    padding: 14px;
}
SongCard:hover {
    border: 2px solid #00E5FF;
    background: rgba(0, 229, 255, 0.05);
    color: #FFFFFF;
}
SongCard[track="1"] {
    background: rgba(0, 229, 255, 0.15);
    border: 2px solid #00E5FF;
    color: #00E5FF;
}
SongCard[track="2"] {
    background: rgba(255, 42, 109, 0.15);
    border: 2px solid #FF2A6D;
    color: #FF2A6D;
}
QPushButton#BtnStart {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #00E5FF, stop:1 #B28DFF);
    color: #0A0A14;
    border: none;
    border-radius: 20px;
    padding: 18px 40px;
    font-size: 20px;
    font-weight: 900;
    letter-spacing: 2px;
}
QPushButton#BtnStart:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #33EEFF, stop:1 #C6A8FF);
}
QPushButton#BtnStart:pressed {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #00B3CC, stop:1 #895CFF);
}
QPushButton#BtnStart:disabled {
    background: rgba(255, 255, 255, 0.1);
    color: rgba(255, 255, 255, 0.3);
}
QPushButton#BtnRandom {
    background: transparent;
    color: #B28DFF;
    border: 2px solid #B28DFF;
    border-radius: 16px;
    padding: 14px 26px;
    font-size: 16px;
    font-weight: 800;
    letter-spacing: 1px;
}
QPushButton#BtnRandom:hover {
    background: rgba(178, 141, 255, 0.1);
}
QPushButton#BtnStop {
    background: transparent;
    color: #FF2A6D;
    border: 2px solid #FF2A6D;
    border-radius: 16px;
    padding: 14px 28px;
    font-size: 18px;
    font-weight: 800;
    letter-spacing: 1px;
}
QPushButton#BtnStop:hover {
    background: rgba(255, 42, 109, 0.1);
}
QScrollArea#SongScroll, QWidget#SongGrid {
    background: transparent;
    border: none;
}
QScrollArea#SongScroll QScrollBar:vertical {
    background: rgba(255, 255, 255, 0.04);
    width: 10px;
    margin: 0;
    border-radius: 5px;
}
QScrollArea#SongScroll QScrollBar::handle:vertical {
    background: rgba(0, 229, 255, 0.45);
    min-height: 40px;
    border-radius: 5px;
}
QScrollArea#SongScroll QScrollBar::handle:vertical:hover {
    background: #00E5FF;
}
QScrollArea#SongScroll QScrollBar::add-line:vertical,
QScrollArea#SongScroll QScrollBar::sub-line:vertical,
QScrollArea#SongScroll QScrollBar::add-page:vertical,
QScrollArea#SongScroll QScrollBar::sub-page:vertical {
    background: none;
    height: 0;
}
"""
