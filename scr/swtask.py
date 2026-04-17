"""
ConMusic - Hand Gesture Audio Mixer
Main Entry Point

Modular architecture:
- core.py: Audio/video processing logic
- ui.py: UI components and design
- swtask.py: Application bootstrap
"""

import sys
from PySide6 import QtCore, QtWidgets
from ui import MainWindow

if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    # macOS에서 GUI 창이 앞으로 나오도록 설정
    app.setAttribute(QtCore.Qt.AA_DontShowIconsInMenus, False)
    
    win = MainWindow()
    win.show()
    win.raise_()
    win.activateWindow()
    
    print("GUI 창이 열렸습니다!")
    sys.exit(app.exec())
