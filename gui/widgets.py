"""Свои виджеты окна."""
from PySide6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from gui.text import short_count, shorten, side_label, tr


class ResultRow(QWidget):
    """Строка результата поиска: название и одна строка описания."""

    def __init__(self, hit: dict, in_pack: bool):
        super().__init__()
        self.setObjectName("row")
        side = side_label(hit.get("client_side"), hit.get("server_side"))
        downloads_text = f"{short_count(hit['downloads'])} " + tr("загрузок", "downloads")
        parts = ([side] if side else []) + [downloads_text, shorten(hit["description"])]
        self._meta = " · ".join(parts)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)
        self.title = QLabel(hit["title"])
        self.title.setObjectName("rowTitle")
        self.meta = QLabel()
        self.meta.setObjectName("muted")
        for label in (self.title, self.meta):
            # Ignored: длинная строка обрезается по краю, а не раздвигает список и не рождает горизонтальный скролл
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            layout.addWidget(label)
        self.setToolTip(hit["description"])
        self.set_in_pack(in_pack)

    def set_in_pack(self, flag: bool) -> None:
        self.meta.setText((tr("В сборке · ", "In build · ") if flag else "") + self._meta)
