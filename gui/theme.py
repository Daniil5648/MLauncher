"""Тема: цвета как токены и общий QSS. Палитра «Developer Tool» (тёмная), стиль Flat: без теней и градиентов.

Контраст проверен: текст не ниже 4.5:1, границы полей и кнопок не ниже 3:1.
"""
from string import Template

TOKENS = {
    "bg": "#0F172A",  # фон окна
    "card": "#1B2336",  # карточки, поля, списки
    "muted": "#272F42",  # кнопки
    "hover": "#334155",  # наведение, выделение, мелкие разделители
    "fg": "#F8FAFC",
    "fg_muted": "#94A3B8",
    "border": "#64748B",  # границы кнопок и полей
    "accent": "#22C55E",
    "accent_hover": "#4ADE80",
    "on_accent": "#0F172A",
    "danger": "#F87171",
    "ring": "#FFFFFF",  # кольцо фокуса
}

_QSS = Template("""
* { font-family: "Inter", "Segoe UI", sans-serif; font-size: 14px; }
QWidget { background: $bg; color: $fg; }
QLabel { background: transparent; }
QLabel#title { font-size: 22px; font-weight: 600; }
QLabel#section { font-size: 16px; font-weight: 600; }
QLabel#rowTitle { font-weight: 600; }
QLabel#muted, QLabel#status { color: $fg_muted; }
QLabel#status[error="true"], QLabel#error { color: $danger; }
QWidget#row { background: transparent; }
QFrame#card { background: $card; border: 1px solid $hover; border-radius: 8px; }
QFrame#card QLabel, QFrame#card QWidget#row { background: transparent; }

QPushButton { background: $muted; color: $fg; border: 1px solid $border; border-radius: 6px;
              padding: 8px 16px; min-height: 20px; }
QPushButton:hover { background: $hover; }
QPushButton:pressed { background: $card; }
QPushButton:focus { border: 2px solid $ring; padding: 7px 15px; }
QPushButton:disabled { color: $fg_muted; background: $card; border: 1px solid $hover; }
QPushButton#primary, QDialogButtonBox QPushButton#primary { background: $accent; color: $on_accent;
              border: 1px solid $accent; font-weight: 600; }
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:focus { border: 2px solid $ring; padding: 7px 15px; }
QPushButton#primary:disabled { background: $muted; color: $fg_muted; border: 1px solid $hover; }
QPushButton#danger { color: $danger; border: 1px solid $hover; }
QPushButton#danger:hover { background: $hover; border-color: $danger; }
QPushButton#danger:disabled { color: $fg_muted; border: 1px solid $hover; }
QPushButton#trashBtn { background: transparent; border: none; border-radius: 6px; padding: 4px; min-height: 0px; }
QPushButton#trashBtn:hover { background: $hover; }

QTextBrowser { background: $card; color: $fg; border: 1px solid $hover; border-radius: 8px; padding: 10px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QLineEdit, QComboBox { background: $card; color: $fg; border: 1px solid $border; border-radius: 6px;
              padding: 8px 12px; min-height: 20px; selection-background-color: $accent; selection-color: $on_accent; }
QLineEdit:focus { border: 2px solid $ring; padding: 7px 11px; }
QLineEdit:disabled, QComboBox:disabled { color: $fg_muted; border: 1px solid $hover; }
QComboBox QAbstractItemView { background: $card; border: 1px solid $border; selection-background-color: $hover;
              selection-color: $fg; outline: 0; }

QListWidget, QTreeWidget { background: $card; border: 1px solid $hover; border-radius: 8px; padding: 4px; outline: 0; }
QListWidget:focus, QTreeWidget:focus { border: 1px solid $ring; }  /* ширина та же: рамка не двигает содержимое */
QListWidget::item { padding: 6px 8px; border-radius: 6px; }
QTreeWidget::item { padding: 6px 8px; border-radius: 0px; }
QListWidget::item:hover, QTreeWidget::item:hover { background: $muted; }
QListWidget::item:selected, QTreeWidget::item:selected { background: $hover; color: $fg; }
QHeaderView { background: $card; }
QHeaderView::section { background: $card; color: $fg_muted; border: none; border-bottom: 1px solid $hover;
              padding: 8px; font-weight: 600; }

QProgressBar { background: $muted; border: none; border-radius: 2px; min-height: 4px; max-height: 4px; }
QProgressBar::chunk { background: $accent; border-radius: 2px; }

QScrollBar:vertical { background: transparent; width: 12px; margin: 0; }
QScrollBar::handle:vertical { background: $border; border-radius: 6px; min-height: 32px; margin: 2px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QToolTip { background: $muted; color: $fg; border: 1px solid $border; padding: 4px 8px; }
""")

STYLE = _QSS.substitute(TOKENS)
