"""Точка входа: python app.py"""
import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from gui.main_window import APP, MainWindow
from gui.theme import STYLE


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP)
    app.setStyle("Fusion")  # одна и та же основа для QSS на любой ОС
    app.setStyleSheet(STYLE)
    icon_path = Path(__file__).resolve().parent / "icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
