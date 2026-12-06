"""Диалоги: новая сборка, выбор версии для переноса, отчёт переноса, план синхронизации, карточка мода."""
import re

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from gui.text import blocked_report_html, short_count, side_label, tr
from gui.theme import TOKENS

LOADERS = ["fabric", "forge", "neoforge", "quilt"]
_OK = QDialogButtonBox.StandardButton.Ok
_CANCEL = QDialogButtonBox.StandardButton.Cancel


def _layout(dialog: QDialog) -> QVBoxLayout:
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(16)
    return layout


def _buttons(dialog: QDialog, ok_text: str, cancel_text: str | None = None) -> QDialogButtonBox:
    box = QDialogButtonBox(_OK | _CANCEL)
    ok = box.button(_OK)
    ok.setText(ok_text)
    ok.setObjectName("primary")
    ok.setDefault(True)
    box.button(_CANCEL).setText(cancel_text if cancel_text is not None else tr("Отмена", "Cancel"))
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


def _label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(wrap)
    if name:
        label.setObjectName(name)
    return label


class ClickPopupComboBox(QComboBox):
    """Редактируемый выпадающий список, который открывается при клике на текстовое поле."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditable(True)
        if self.lineEdit() is not None:
            self.lineEdit().installEventFilter(self)

    def eventFilter(self, obj, event):
        if (
            obj is self.lineEdit()
            and event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and self.count() > 0
        ):
            self.showPopup()
        return super().eventFilter(obj, event)


def _version_combo(versions: list[str]) -> QComboBox:
    combo = ClickPopupComboBox()
    combo.addItems(versions)
    combo.lineEdit().setPlaceholderText(tr("например 1.21.1", "e.g. 1.21.1"))
    return combo


class NewPackDialog(QDialog):
    def __init__(self, versions: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Новая сборка", "New Build"))
        self.setMinimumWidth(440)
        layout = _layout(self)
        form = QFormLayout()
        form.setSpacing(12)
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("Например: Моя сборка", "e.g. My Build"))
        self.version = _version_combo(versions)
        self.loader = QComboBox()
        self.loader.addItems(LOADERS)
        form.addRow(tr("Название", "Name"), self.name)
        form.addRow(tr("Версия игры", "Game version"), self.version)
        form.addRow(tr("Загрузчик", "Loader"), self.loader)
        layout.addLayout(form)
        if not versions:
            layout.addWidget(_label(tr("Список версий не загрузился. Введи версию игры вручную.", "Version list failed to load. Enter game version manually."), "muted"))
        self.error = _label("", "error")
        self.error.setMinimumHeight(20)  # место под ошибку занято заранее: окно не прыгает
        layout.addWidget(self.error)
        layout.addWidget(_buttons(self, tr("Создать", "Create")))
        self.name.setFocus()

    def values(self) -> tuple[str, str, str]:
        return self.name.text().strip(), self.version.currentText().strip(), self.loader.currentText()

    def accept(self) -> None:
        name, version, _ = self.values()
        if not name:
            self.error.setText(tr("Введи название сборки.", "Enter a build name."))
            self.name.setFocus()
        elif not version:
            self.error.setText(tr("Введи версию игры, например 1.21.1.", "Enter a game version, e.g. 1.21.1."))
            self.version.setFocus()
        else:
            super().accept()


class MigrateDialog(QDialog):
    def __init__(self, pack, versions: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Перенос на другую версию", "Migrate to Another Version"))
        self.setMinimumWidth(460)
        layout = _layout(self)
        layout.addWidget(_label(tr(f"Сборка «{pack.name}»: сейчас {pack.game_version} · {pack.loader}", f"Build “{pack.name}”: currently {pack.game_version} · {pack.loader}"), "section"))
        layout.addWidget(
            _label(
                tr(
                    "Программа проверит каждый выбранный мод и покажет, какие уже вышли на нужной версии. "
                    "Старая сборка не изменится: результат можно сохранить отдельным файлом.",
                    "The app will check each selected mod and show which ones are available for the target version. "
                    "The old build will stay untouched; the result is saved as a separate build.",
                ),
                "muted",
            )
        )
        layout.addWidget(_label(tr("Версия игры, на которую переносим", "Target game version")))
        self.version = _version_combo(versions)
        layout.addWidget(self.version)
        self.error = _label("", "error")
        self.error.setMinimumHeight(20)
        layout.addWidget(self.error)
        layout.addWidget(_buttons(self, tr("Проверить", "Check")))

    def target(self) -> str:
        return self.version.currentText().strip()

    def accept(self) -> None:
        if not self.target():
            self.error.setText(tr("Введи версию игры, например 1.21.4.", "Enter a game version, e.g. 1.21.4."))
            self.version.setFocus()
        else:
            super().accept()


def _tree(headers: list[str]) -> QTreeWidget:
    tree = QTreeWidget()
    tree.setHeaderLabels(headers)
    tree.setRootIsDecorated(False)
    tree.setUniformRowHeights(True)
    return tree


class MigrationReport(QDialog):
    """Отчёт переноса. Принять = «сохранить как новую сборку», закрыть = ничего не сохранять."""

    def __init__(self, old, target: str, result, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr(f"Перенос на {target}", f"Migrate to {target}"))
        self.resize(780, 500)
        titles = {m.project_id: m.title or m.filename for m in old.mods}
        titles.update({m.project_id: m.title or m.filename for m in result.pack.mods})
        chosen = sum(m.explicit for m in old.mods)

        layout = _layout(self)
        layout.addWidget(
            _label(
                tr(
                    f"{old.game_version} → {target}: перенесено {len(result.moved)} из {chosen} выбранных",
                    f"{old.game_version} → {target}: migrated {len(result.moved)} of {chosen} selected",
                ),
                "section",
            )
        )
        tree = _tree([tr("Мод", "Mod"), tr("Результат", "Result"), tr("Подробности", "Details")])
        # сначала то, что требует внимания; цвет всегда дублируется текстом в колонке «Результат»
        self._target = target
        self._blocked_items = [
            (titles.get(pid, pid), result.explain.get(pid) or list(problems), pid) for pid, problems in result.blocked
        ]
        rows = [(title, tr("Не перенесён", "Not migrated"), reasons[0], "danger") for title, reasons, _ in self._blocked_items]
        rows += [(titles.get(pid, pid), tr("Новая зависимость", "New dependency"), tr("добавлена автоматически", "added automatically"), "fg") for pid in result.new_deps]
        rows += [
            (
                titles.get(pid, pid),
                tr("Перенесён", "Migrated"),
                tr("та же версия подходит", "same version works") if old_v == new_v else f"{old_v} → {new_v}",
                "accent",
            )
            for pid, old_v, new_v in result.moved
        ]
        for title, status, details, color in rows:
            item = QTreeWidgetItem([title, status, details])
            item.setForeground(1, QColor(TOKENS[color]))
            item.setToolTip(2, details)
            tree.addTopLevelItem(item)
        header = tree.header()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        tree.setColumnWidth(0, 250)
        tree.setColumnWidth(1, 150)
        layout.addWidget(tree, 1)
        if result.blocked:
            layout.addWidget(
                _label(
                    tr(
                        "Моды со статусом «Не перенесён» в новую сборку не попадут. Причины и что делать: кнопка «Подробнее».",
                        "Mods marked “Not migrated” won't be included in the new build. See “Details” for reasons.",
                    ),
                    "muted",
                )
            )
        box = _buttons(self, tr("Сохранить как новую сборку", "Save as New Build"), tr("Закрыть", "Close"))
        box.button(_OK).setEnabled(bool(result.pack.mods))
        row = QHBoxLayout()
        if self._blocked_items:  # кнопка слева от «Сохранить» и только если есть что объяснять
            details = QPushButton(tr(f"Подробнее ({len(self._blocked_items)})", f"Details ({len(self._blocked_items)})"))
            details.setToolTip(tr("Почему эти моды не перенеслись и что можно сделать", "Why these mods were not migrated and what you can do"))
            details.setAutoDefault(False)  # Enter по-прежнему нажимает «Сохранить»
            details.clicked.connect(self.show_details)
            row.addWidget(details)
        row.addStretch(1)
        row.addWidget(box)
        layout.addLayout(row)

    def show_details(self, *_) -> None:
        BlockedDetailsDialog(self._target, self._blocked_items, self).exec()


class BlockedDetailsDialog(QDialog):
    """Подробно, почему моды не перенеслись: причины, ссылка на страницу мода и что можно сделать."""

    def __init__(self, target: str, items: list[tuple[str, list[str], str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Почему моды не перенеслись", "Why Mods Were Not Migrated"))
        self.resize(640, 540)
        layout = _layout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setAccessibleName(tr("Причины, по которым моды не перенеслись", "Reasons mods were not migrated"))
        browser.document().setDefaultStyleSheet(f"a {{ color: {TOKENS['accent']}; }} h3 {{ margin-bottom: 0; }}")
        browser.setHtml(blocked_report_html(target, items))
        layout.addWidget(browser, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        close = QPushButton(tr("Закрыть", "Close"))
        close.setObjectName("primary")
        close.setDefault(True)
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)


class SyncPlanDialog(QDialog):
    """План изменений папки mods. Принять = применить."""

    def __init__(self, plan, folder: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Установка в папку", "Install to Folder"))
        self.resize(720, 520)
        layout = _layout(self)
        layout.addWidget(_label(tr("Что изменится в папке", "Planned folder changes"), "section"))
        layout.addWidget(_label(folder, "muted"))

        tree = QTreeWidget()
        tree.setHeaderHidden(True)
        groups = [
            (tr("Скачать", "Download"), [m.filename for m in plan.install], True, "fg"),
            (tr("Убрать в корзину: другие версии модов из сборки", "Move to trash: other versions from build"), plan.trash, True, "fg"),
            (tr("Конфликт: имя занято чужим файлом", "Conflict: filename taken by another file"), plan.conflicts, True, "danger"),
            (tr("Не трогаю: не из сборки или не опознаны", "Untouched: not in build or unrecognized"), plan.foreign, False, "fg_muted"),
        ]
        for title, names, expanded, color in groups:
            if not names:
                continue
            top = QTreeWidgetItem([f"{title} ({len(names)})"])
            top.setForeground(0, QColor(TOKENS[color]))
            for name in names:
                top.addChild(QTreeWidgetItem([name]))
            tree.addTopLevelItem(top)
            top.setExpanded(expanded)
        layout.addWidget(tree, 1)

        nothing = not (plan.install or plan.trash)
        layout.addWidget(_label(tr(f"Уже на месте: {len(plan.keep)}", f"Already in place: {len(plan.keep)}"), "muted"))
        if plan.conflicts:
            verdict = _label(tr("Есть конфликт имён: пока он не устранён, ничего менять не будем.", "Filename conflict detected: nothing will be changed until resolved."), "error")
        elif nothing:
            verdict = _label(tr("Папка уже соответствует сборке.", "Folder already matches the build."), "muted")
        else:
            verdict = _label(
                tr(
                    "Скачанные файлы проверяются по хешу. Убранное не удаляется: оно уходит в подпапку .modmanager-trash.",
                    "Downloaded files are verified by hash. Replaced files are moved to .modmanager-trash instead of being deleted.",
                ),
                "muted",
            )
        layout.addWidget(verdict)
        can_apply = not plan.conflicts and not nothing
        box = _buttons(self, tr("Применить", "Apply"), tr("Отмена", "Cancel") if can_apply else tr("Закрыть", "Close"))
        box.button(_OK).setEnabled(can_apply)
        layout.addWidget(box)


def _strip_description_images(text: str) -> str:
    """Готовит описание мода для QTextBrowser: убирает внешние картинки и переводит HTML-блоки в чистый Markdown."""
    # Ссылки-картинки вида [![alt](img)](href) и reference-варианты [![alt][ref1]][ref2]
    text = re.sub(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", "", text)
    text = re.sub(r"\[!\[[^\]]*\]\[[^\]]*\]\]\[[^\]]*\]", "", text)
    # Обычные и reference Markdown-картинки ![alt](url) / ![alt][ref]
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    text = re.sub(r"!\[[^\]]*\]\[[^\]]*\]", "", text)
    # HTML-теги <img ...>
    text = re.sub(r"<img\b[^>]*>", "", text, flags=re.IGNORECASE)

    # Раскрываем <details><summary>...</summary>...</details>
    text = re.sub(
        r"<summary\b[^>]*>(.*?)</summary>",
        lambda m: f"\n\n**{' '.join(m.group(1).split())}**\n\n",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    text = re.sub(r"</?details\b[^>]*>", "\n\n", text, flags=re.IGNORECASE)

    # Заголовки <h1>..<h6> -> Markdown
    for level in range(1, 7):
        text = re.sub(
            rf"<h{level}\b[^>]*>(.*?)</h{level}>",
            lambda m, lvl=level: f"\n\n{'#' * lvl} {' '.join(m.group(1).split())}\n\n",
            text,
            flags=re.IGNORECASE | re.DOTALL,
        )

    # Ссылки <a href="url">text</a> -> [text](url) (если внутри была только картинка — удаляем)
    text = re.sub(
        r'<a\b[^>]*href=["\']([^"\']*)["\'][^>]*>(.*?)</a>',
        lambda m: f"[{' '.join(m.group(2).split())}]({m.group(1)})" if m.group(2).strip() else "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )

    # Форматирование текста и списки
    text = re.sub(r"<(?:strong|b)\b[^>]*>(.*?)</(?:strong|b)>", lambda m: f"**{m.group(1).strip()}**", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<(?:em|i)\b[^>]*>(.*?)</(?:em|i)>", lambda m: f"*{m.group(1).strip()}*", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<code\b[^>]*>(.*?)</code>", lambda m: f"`{m.group(1).strip()}`", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<hr\s*/?>", "\n\n---\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:ul|ol)\b[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(
        r"<li\b[^>]*>(.*?)</li>",
        lambda m: f"\n- {' '.join(m.group(1).split())}\n" if m.group(1).strip() else "",
        text,
        flags=re.IGNORECASE | re.DOTALL,
    )

    # Снимаем оставшиеся обёртки (<p>, <div>, <center>, <span>, <a> и др.), чтобы Qt md4c не ломал разметку
    text = re.sub(r"</?(?:p|div|center|span|a|table|thead|tbody|tr|th|td|font|sup|sub)\b[^>]*>", "\n", text, flags=re.IGNORECASE)

    # Пустые Markdown-пункты списка (- , * , + , 1. )
    text = re.sub(r"(?m)^\s*(?:[-*+]|\d+\.)\s*$\n?", "", text)
    # Убираем дублирующиеся разделители --- подряд
    text = re.sub(r"(?:\n\s*---\s*){2,}", "\n\n---\n\n", text)
    # Лишние пустые строки
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


class _ImagePreviewDialog(QDialog):
    """Увеличенный просмотр скриншота мода."""

    def __init__(self, pixmap: QPixmap, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title or tr("Скриншот", "Screenshot"))
        self.resize(860, 560)
        layout = _layout(self)
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        dpr = self.devicePixelRatioF() or 1.0
        max_w, max_h = int(800 * dpr), int(480 * dpr)
        if pixmap.width() > max_w or pixmap.height() > max_h:
            shown = pixmap.scaled(max_w, max_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        else:
            shown = QPixmap(pixmap)
        shown.setDevicePixelRatio(dpr)
        label.setPixmap(shown)
        layout.addWidget(label, 1)
        close_btn = QPushButton(tr("Закрыть", "Close"))
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignRight)


class ModDetailsDialog(QDialog):
    """Карточка мода: иконка, описание, категории, ссылки и галерея скриншотов."""

    def __init__(self, details: dict, in_pack: bool = False, can_add: bool = False, parent=None):
        super().__init__(parent)
        project = details["project"]
        title = project.get("title") or project.get("slug") or tr("Мод", "Mod")
        self.setWindowTitle(title)
        self.resize(800, 740)
        self.setMinimumSize(640, 560)
        layout = _layout(self)

        # Шапка: иконка + название + метаданные
        header = QHBoxLayout()
        header.setSpacing(16)
        if details.get("icon"):
            pix = QPixmap()
            if pix.loadFromData(details["icon"]):
                icon_lbl = QLabel()
                icon_lbl.setFixedSize(64, 64)
                icon_lbl.setPixmap(pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                header.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(4)
        info.addWidget(_label(title, "title"))
        if project.get("description"):
            info.addWidget(_label(project["description"], "muted"))

        meta_parts = []
        side = side_label(project.get("client_side"), project.get("server_side"))
        if side:
            meta_parts.append(side)
        if project.get("downloads") is not None:
            meta_parts.append(tr(f"Загрузок: {short_count(project['downloads'])}", f"Downloads: {short_count(project['downloads'])}"))
        if project.get("followers") is not None:
            meta_parts.append(tr(f"Подписчиков: {short_count(project['followers'])}", f"Followers: {short_count(project['followers'])}"))
        if project.get("categories"):
            meta_parts.append(tr("Категории: ", "Categories: ") + ", ".join(project["categories"][:5]))
        license_info = project.get("license") or {}
        if isinstance(license_info, dict) and license_info.get("id"):
            meta_parts.append(tr(f"Лицензия: {license_info['id']}", f"License: {license_info['id']}"))
        if meta_parts:
            info.addWidget(_label(" · ".join(meta_parts), "muted"))

        slug = project.get("slug") or project.get("id")
        if slug:
            link = QLabel(f'<a href="https://modrinth.com/mod/{slug}" style="color: {TOKENS["accent"]};">{tr("Открыть на Modrinth", "Open on Modrinth")}</a>')
            link.setOpenExternalLinks(True)
            info.addWidget(link)
        header.addLayout(info, 1)
        layout.addLayout(header)

        # Галерея скриншотов (если есть)
        gallery = details.get("gallery") or []
        if gallery:
            layout.addWidget(_label(tr("Скриншоты (нажми для увеличения)", "Screenshots (click to enlarge)"), "section"))
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFixedHeight(156)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            strip_host = QWidget()
            strip = QHBoxLayout(strip_host)
            strip.setContentsMargins(0, 0, 0, 4)
            strip.setSpacing(10)
            for item, raw in gallery:
                pix = QPixmap()
                if not pix.loadFromData(raw):
                    continue
                thumb = QPushButton()
                thumb.setFlat(True)
                thumb.setCursor(Qt.CursorShape.PointingHandCursor)
                scaled = pix.scaled(220, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                thumb.setIcon(scaled)
                thumb.setIconSize(scaled.size())
                thumb.setFixedSize(scaled.size().width() + 8, scaled.size().height() + 8)
                caption = item.get("title") or item.get("description") or title
                thumb.setToolTip(caption)
                thumb.clicked.connect(lambda _=False, p=pix, t=caption: _ImagePreviewDialog(p, t, self).exec())
                strip.addWidget(thumb)
            strip.addStretch(1)
            scroll.setWidget(strip_host)
            layout.addWidget(scroll)

        # Полное описание
        layout.addWidget(_label(tr("Описание", "Description"), "section"))
        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        body.setMinimumHeight(280)
        raw_body = project.get("body") or project.get("description") or ""
        cleaned_body = _strip_description_images(raw_body)
        body.setMarkdown(cleaned_body or project.get("description") or tr("Описание отсутствует.", "No description."))
        layout.addWidget(body, 1)

        # Кнопки
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        if can_add and not in_pack:
            add_btn = QPushButton(tr("Добавить в сборку", "Add to Build"))
            add_btn.setObjectName("primary")
            add_btn.clicked.connect(self.accept)
            buttons.addWidget(add_btn)
        close_btn = QPushButton(tr("Закрыть", "Close"))
        close_btn.clicked.connect(self.reject)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)


class ScanFolderDialog(QDialog):
    """Результат сканирования папки mods: найденные моды, определённые версия и загрузчик, сохранение в сборку."""

    def __init__(self, imported, folder: str, versions: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Сканирование папки с модами", "Scan Mods Folder"))
        self.resize(740, 560)
        layout = _layout(self)
        layout.addWidget(_label(tr(f"Папка: {folder}", f"Folder: {folder}"), "muted"))

        form = QFormLayout()
        form.setSpacing(10)
        self.name = QLineEdit(imported.pack.name)
        self.name.setPlaceholderText(tr("Например: Моя сборка", "e.g. My Build"))
        self.version = _version_combo(versions)
        if imported.pack.game_version:
            self.version.setCurrentText(imported.pack.game_version)
        self.loader = QComboBox()
        self.loader.addItems(LOADERS)
        if imported.pack.loader:
            if imported.pack.loader not in LOADERS:
                self.loader.addItem(imported.pack.loader)
            self.loader.setCurrentText(imported.pack.loader)
        form.addRow(tr("Название сборки", "Build name"), self.name)
        form.addRow(tr("Определённая версия", "Detected version"), self.version)
        form.addRow(tr("Определённый загрузчик", "Detected loader"), self.loader)
        layout.addLayout(form)

        mismatch = set(imported.mismatch)
        layout.addWidget(
            _label(
                tr(
                    f"Опознано модов: {len(imported.pack.mods)} · Не опознано: {len(imported.unknown)}",
                    f"Recognized mods: {len(imported.pack.mods)} · Unrecognized: {len(imported.unknown)}",
                ),
                "section",
            )
        )
        tree = _tree([tr("Мод / файл", "Mod / File"), tr("Версия", "Version"), tr("Статус", "Status")])
        for mod in imported.pack.mods:
            role = tr("выбран", "selected") if mod.explicit else tr("зависимость", "dependency")
            if mod.filename in mismatch:
                status = tr(f"{role} · несовпадение", f"{role} · mismatch")
                color = "danger"
            else:
                status = role
                color = "accent" if mod.explicit else "fg_muted"
            item = QTreeWidgetItem([mod.title or mod.filename, mod.version_number, status])
            item.setForeground(2, QColor(TOKENS[color]))
            item.setToolTip(0, mod.filename)
            tree.addTopLevelItem(item)
        for fn in imported.unknown:
            item = QTreeWidgetItem([fn, "—", tr("не найден на Modrinth", "not found on Modrinth")])
            item.setForeground(2, QColor(TOKENS["fg_muted"]))
            tree.addTopLevelItem(item)
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(tree, 1)

        self.error = _label("", "error")
        self.error.setMinimumHeight(20)
        if not imported.pack.mods:
            self.error.setText(tr("Ни один мод не опознан на Modrinth — сохранять нечего.", "No mods recognized on Modrinth — nothing to save."))
        layout.addWidget(self.error)

        box = _buttons(self, tr("Сохранить сборку", "Save Build"))
        box.button(_OK).setEnabled(bool(imported.pack.mods))
        layout.addWidget(box)

    def values(self) -> tuple[str, str, str]:
        return self.name.text().strip(), self.version.currentText().strip(), self.loader.currentText().strip()

    def accept(self) -> None:
        name, version, _ = self.values()
        if not name:
            self.error.setText(tr("Введи название сборки.", "Enter a build name."))
            self.name.setFocus()
        elif not version:
            self.error.setText(tr("Укажи версию игры.", "Specify a game version."))
            self.version.setFocus()
        else:
            super().accept()
