"""Главное окно: список модов сборки, поиск и добавление, перенос на другую версию, установка в папку."""
from functools import partial
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core import modrinth, settings
from core.folder import apply_sync, plan_sync, scan_folder
from core.migrate import migrate
from core.pack import Pack, builds_dir, import_build, list_builds, safe_pack_filename, unique_build_path
from core.resolver import fill_titles, name_of, plan_install, plan_remove
from gui.dialogs import MigrateDialog, MigrationReport, ModDetailsDialog, NewPackDialog, ScanFolderDialog, SyncPlanDialog
from gui.text import get_lang, mods_word, set_lang, tr
from gui.theme import TOKENS
from gui.widgets import ResultRow
from gui.worker import Task

APP = "MLauncher"
PACK_FILTER = "Сборки (*.json)"


def _button(text: str, handler, primary: bool = False, tip: str = "") -> QPushButton:
    button = QPushButton(text)
    if primary:
        button.setObjectName("primary")
    if tip:
        button.setToolTip(tip)
    button.clicked.connect(handler)
    return button


def _card() -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(12)
    return card, layout


def _label(text: str = "", name: str = "") -> QLabel:
    label = QLabel(text)
    if name:
        label.setObjectName(name)
    return label


def _trash_icon() -> QIcon:
    size = 48  # 3x суперсэмплинг для чёткой векторной иконки на любом DPI
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    pix.setDevicePixelRatio(3.0)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(16.0 / 24.0, 16.0 / 24.0)
    pen = QPen(QColor(TOKENS["danger"]), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)

    path = QPainterPath()
    # Крышка
    path.moveTo(3, 6)
    path.lineTo(21, 6)
    # Ручка крышки
    path.moveTo(8, 6)
    path.lineTo(8, 4)
    path.quadTo(8, 2, 10, 2)
    path.lineTo(14, 2)
    path.quadTo(16, 2, 16, 4)
    path.lineTo(16, 6)
    # Корпус корзины
    path.moveTo(5, 6)
    path.lineTo(6, 20)
    path.quadTo(6, 22, 8, 22)
    path.lineTo(16, 22)
    path.quadTo(18, 22, 18, 20)
    path.lineTo(19, 6)
    # Внутренние линии
    path.moveTo(10, 11)
    path.lineTo(10, 17)
    path.moveTo(14, 11)
    path.lineTo(14, 17)

    painter.drawPath(path)
    painter.end()
    return QIcon(pix)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.pack: Pack | None = None
        self.pack_path: Path | None = None
        self.hits: list[dict] = []
        self.versions: list[str] = []
        self._tasks: list[Task] = []
        self._busy = False
        self._undo = None  # (сборка, моды до удаления, id модов после удаления): для кнопки «Вернуть»
        set_lang(str(settings.get("language", "ru")))
        self.setWindowTitle(APP)
        self.resize(1040, 680)
        self.setMinimumSize(880, 560)
        self._build()
        self._retranslate()
        self._refresh()
        # список версий игры для выпадающих списков; если не загрузится, в диалогах можно ввести версию руками
        self.run_task(modrinth.game_versions, self._got_versions, quiet=True)

    # ---------- построение окна ----------

    def _build(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 24, 24, 16)
        outer.setSpacing(16)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title = _label(APP, "title")
        self.subtitle = _label("", "muted")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Русский", "ru")
        self.lang_combo.addItem("English", "en")
        self.lang_combo.setCurrentIndex(1 if get_lang() == "en" else 0)
        self.lang_combo.setAccessibleName("Language / Язык")
        self.lang_combo.currentIndexChanged.connect(self._on_language_changed)
        self.btn_import = _button("Импорт…", self.import_pack, tip="Добавить сборку из файла .json (например, от друга)")
        self.btn_export = _button("Экспорт…", self.export_pack, tip="Сохранить сборку в файл, чтобы поделиться")
        self.btn_builds = _button("Все сборки", self.show_builds, tip="Вернуться к списку сборок")
        for button in (self.lang_combo, self.btn_import, self.btn_export, self.btn_builds):
            head.addWidget(button)
        outer.addLayout(head)

        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_empty())
        self.pages.addWidget(self._build_workspace())
        outer.addWidget(self.pages, 1)

        # полоса прогресса занимает место всегда (в покое пустая): при запуске задачи ничего не прыгает
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status = _label("", "status")
        self.status.setWordWrap(True)
        self.status.setMinimumHeight(40)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        outer.addWidget(self.progress)
        outer.addWidget(self.status)

        for keys, handler in (("Ctrl+N", self.new_pack), ("Ctrl+F", self._focus_search), ("Ctrl+Z", self.undo_remove)):
            QShortcut(QKeySequence(keys), self).activated.connect(handler)

    def _build_empty(self) -> QWidget:
        card, layout = _card()
        self.builds_section = _label("Мои сборки", "section")
        layout.addWidget(self.builds_section)
        self.builds_hint = _label(
            "Все созданные и перенесённые сборки автоматически сохраняются в папку builds.",
            "muted",
        )
        self.builds_hint.setWordWrap(True)
        layout.addWidget(self.builds_hint)

        self.builds_tree = QTreeWidget()
        self.builds_tree.setHeaderLabels(["Сборка", "Версия", "Загрузчик", "Модов", ""])
        self.builds_tree.setRootIsDecorated(False)
        self.builds_tree.setUniformRowHeights(True)
        self.builds_tree.setAccessibleName("Список сохранённых сборок")
        header = self.builds_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        self.builds_tree.setColumnWidth(4, 44)
        self.builds_tree.itemSelectionChanged.connect(self._refresh_actions)
        self.builds_tree.itemActivated.connect(self.open_selected_build)
        layout.addWidget(self.builds_tree, 1)

        buttons = QHBoxLayout()
        self.btn_open_build = _button("Открыть выбранную", self.open_selected_build, primary=True)
        self.btn_rename_build = _button("Переименовать", self.rename_selected_build)
        buttons.addWidget(self.btn_open_build)
        buttons.addWidget(self.btn_rename_build)
        buttons.addStretch(1)
        self.btn_create_build = _button("Создать сборку", self.new_pack, primary=True)
        buttons.addWidget(self.btn_create_build)
        self.btn_scan = _button("Сканировать папку", self.start_scan_folder)
        buttons.addWidget(self.btn_scan)
        layout.addLayout(buttons)
        return card

    def _build_workspace(self) -> QWidget:
        page = QWidget()
        row = QHBoxLayout(page)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(16)

        left, box = _card()
        self.pack_mods_section = _label("Моды в сборке", "section")
        box.addWidget(self.pack_mods_section)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Мод", "Версия", "Роль"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setAccessibleName("Список модов сборки")
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setColumnWidth(1, 190)
        self.tree.itemSelectionChanged.connect(self._refresh_actions)
        self.tree.itemDoubleClicked.connect(self.show_pack_mod_details)
        QShortcut(
            QKeySequence(Qt.Key.Key_Delete),
            self.tree,
            activated=self.remove_selected_mod,
            context=Qt.ShortcutContext.WidgetShortcut,
        )
        box.addWidget(self.tree, 1)
        mod_actions = QHBoxLayout()
        self.btn_pack_details = _button("Подробнее…", self.show_pack_mod_details)
        self.btn_remove = _button("Удалить", self.remove_selected_mod, tip="Del")
        self.btn_remove.setObjectName("danger")
        mod_actions.addWidget(self.btn_pack_details)
        mod_actions.addWidget(self.btn_remove)
        self.btn_undo = _button("Вернуть", self.undo_remove, tip="Ctrl+Z: вернуть удалённые моды")
        mod_actions.addWidget(self.btn_undo)
        mod_actions.addStretch(1)
        box.addLayout(mod_actions)
        self.pack_hint = _label("", "muted")
        self.pack_hint.setWordWrap(True)
        box.addWidget(self.pack_hint)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.btn_migrate = _button("Перенести на версию…", self.start_migrate)
        self.btn_install = _button("Установить в папку…", self.start_install, primary=True)
        actions.addWidget(self.btn_migrate)
        actions.addWidget(self.btn_install)
        box.addLayout(actions)

        right, box = _card()
        self.add_mod_section = _label("Добавить мод", "section")
        box.addWidget(self.add_mod_section)
        search_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Название мода, например sodium")
        self.search.setAccessibleName("Поиск мода")
        self.search.returnPressed.connect(self.do_search)
        self.btn_search = _button("Найти", self.do_search, tip="Enter")
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.btn_search)
        box.addLayout(search_row)
        self.results_info = _label("", "muted")
        self.results_info.setWordWrap(True)
        box.addWidget(self.results_info)
        self.results = QListWidget()
        self.results.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.results.setAccessibleName("Результаты поиска")
        self.results.itemActivated.connect(self.add_selected)  # двойной щелчок или Enter
        self.results.itemSelectionChanged.connect(self._refresh_actions)
        box.addWidget(self.results, 1)
        self.btn_search_details = _button("Подробнее…", self.show_search_mod_details)
        self.btn_add = _button("Добавить в сборку", self.add_selected, primary=True)
        add_row = QHBoxLayout()
        add_row.addWidget(self.btn_search_details)
        add_row.addStretch(1)
        add_row.addWidget(self.btn_add)
        box.addLayout(add_row)

        row.addWidget(left, 5)
        row.addWidget(right, 6)
        return page

    # ---------- состояние и отображение ----------

    def set_status(self, text: str, error: bool = False) -> None:
        self.status.setProperty("error", error)
        self.status.style().unpolish(self.status)  # без этого QSS не заметит смену свойства
        self.status.style().polish(self.status)
        self.status.setText(text)

    def show_error(self, message: str) -> None:
        self.set_status((message.splitlines() or [""])[0], error=True)
        QMessageBox.warning(self, APP, message)

    def _set_busy(self, flag: bool, text: str = "") -> None:
        self._busy = flag
        if flag:
            self.progress.setRange(0, 0)  # бегущая полоска: операция идёт
            self.set_status(text)
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        self._refresh_actions()

    def _refresh_actions(self) -> None:
        has_pack = self.pack is not None
        free = has_pack and not self._busy
        has_mods = has_pack and bool(self.pack.mods)
        has_tree_sel = free and self.tree.currentItem() is not None
        has_hit_sel = free and self.results.currentRow() >= 0
        self.lang_combo.setVisible(not has_pack)
        self.lang_combo.setEnabled(not self._busy)
        self.btn_builds.setVisible(has_pack)
        self.btn_builds.setEnabled(not self._busy)
        self.btn_export.setVisible(has_pack)
        self.btn_export.setEnabled(free)
        self.btn_import.setVisible(not has_pack)
        self.btn_import.setEnabled(not self._busy)
        self.btn_scan.setEnabled(not self._busy)
        has_build_sel = not self._busy and self.builds_tree.currentItem() is not None
        self.btn_open_build.setEnabled(has_build_sel)
        self.btn_rename_build.setEnabled(has_build_sel)
        self.search.setEnabled(free)
        self.btn_search.setEnabled(free)
        self.btn_add.setEnabled(has_hit_sel)
        self.btn_search_details.setEnabled(has_hit_sel)
        self.btn_pack_details.setEnabled(has_tree_sel)
        self.btn_remove.setEnabled(has_tree_sel)
        self.btn_undo.setEnabled(free and self._undo is not None)
        for button in (self.btn_migrate, self.btn_install):
            button.setEnabled(free and has_mods)
            button.setToolTip("" if has_mods or not has_pack else tr("В сборке пока нет модов", "No mods in build yet"))

    def _on_language_changed(self) -> None:
        code = self.lang_combo.currentData() or "ru"
        if code == get_lang():
            return
        set_lang(code)
        settings.set_value("language", code)
        self._retranslate()
        self._refresh()

    def _retranslate(self) -> None:
        self.btn_import.setText(tr("Импорт…", "Import…"))
        self.btn_import.setToolTip(tr("Добавить сборку из файла .json (например, от друга)", "Import a build from a .json file"))
        self.btn_export.setText(tr("Экспорт…", "Export…"))
        self.btn_export.setToolTip(tr("Сохранить сборку в файл, чтобы поделиться", "Save build to a .json file to share"))
        self.btn_builds.setText(tr("Все сборки", "All Builds"))
        self.btn_builds.setToolTip(tr("Вернуться к списку сборок", "Back to builds list"))

        self.builds_section.setText(tr("Мои сборки", "My Builds"))
        self.builds_tree.setHeaderLabels([tr("Сборка", "Build"), tr("Версия", "Version"), tr("Загрузчик", "Loader"), tr("Модов", "Mods"), ""])
        self.btn_open_build.setText(tr("Открыть выбранную", "Open Selected"))
        self.btn_rename_build.setText(tr("Переименовать", "Rename"))
        self.btn_create_build.setText(tr("Создать сборку", "Create Build"))
        self.btn_scan.setText(tr("Сканировать папку", "Scan Folder"))

        self.pack_mods_section.setText(tr("Моды в сборке", "Mods in Build"))
        self.tree.setHeaderLabels([tr("Мод", "Mod"), tr("Версия", "Version"), tr("Роль", "Role")])
        self.btn_pack_details.setText(tr("Подробнее…", "Details…"))
        self.btn_remove.setText(tr("Удалить", "Remove"))
        self.btn_undo.setText(tr("Вернуть", "Undo"))
        self.btn_undo.setToolTip(tr("Ctrl+Z: вернуть удалённые моды", "Ctrl+Z: restore removed mods"))
        self.btn_migrate.setText(tr("Перенести на версию…", "Migrate Version…"))
        self.btn_install.setText(tr("Установить в папку…", "Install to Folder…"))

        self.add_mod_section.setText(tr("Добавить мод", "Add Mod"))
        self.search.setPlaceholderText(tr("Название мода, например sodium", "Mod name, e.g. sodium"))
        self.btn_search.setText(tr("Найти", "Search"))
        self.btn_search_details.setText(tr("Подробнее…", "Details…"))
        self.btn_add.setText(tr("Добавить в сборку", "Add to Build"))

    def _refresh(self) -> None:
        pack = self.pack
        if pack is None:
            self.title.setText(APP)
            self.subtitle.setText(tr("Менеджер модов и сборок для Minecraft", "Minecraft Mod & Build Manager"))
            self.setWindowTitle(APP)
            self._refresh_builds()
            self.pages.setCurrentIndex(0)
        else:
            self.title.setText(pack.name)
            self.subtitle.setText(f"{pack.game_version} · {pack.loader} · {mods_word(len(pack.mods))}")
            self.setWindowTitle(f"{pack.name} — {APP}")
            self.results_info.setText(
                tr(
                    f"Поиск учитывает версию игры и загрузчик сборки: {pack.game_version} · {pack.loader}.",
                    f"Search filters by game version and loader: {pack.game_version} · {pack.loader}.",
                )
            )
            self.pages.setCurrentIndex(1)
            self._fill_tree()
        self._refresh_actions()

    def _refresh_builds(self) -> None:
        self.builds_tree.clear()
        builds = list_builds()
        icon = _trash_icon()
        for path, pack in builds:
            item = QTreeWidgetItem([pack.name, pack.game_version, pack.loader, str(len(pack.mods)), ""])
            item.setData(0, Qt.ItemDataRole.UserRole, str(path))
            item.setToolTip(0, str(path))
            self.builds_tree.addTopLevelItem(item)
            del_btn = QPushButton()
            del_btn.setObjectName("trashBtn")
            del_btn.setIcon(icon)
            del_btn.setIconSize(QSize(16, 16))
            del_btn.setToolTip(tr(f"Удалить сборку «{pack.name}»", f"Delete build “{pack.name}”"))
            del_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            del_btn.setFixedSize(28, 28)
            del_btn.setAccessibleName(tr(f"Удалить сборку {pack.name}", f"Delete build {pack.name}"))
            del_btn.clicked.connect(lambda _=False, p=path, n=pack.name: self.delete_build(p, n))
            self.builds_tree.setItemWidget(item, 4, del_btn)
        if builds:
            self.builds_tree.setCurrentItem(self.builds_tree.topLevelItem(0))
            self.builds_hint.setText(
                tr(
                    f"Найдено сборок в папке builds: {len(builds)}. Выбери сборку и нажми «Открыть выбранную» или дважды кликни.",
                    f"Found {len(builds)} builds in builds folder. Select a build and click “Open Selected” or double-click.",
                )
            )
        else:
            self.builds_hint.setText(
                tr(
                    "В папке builds пока нет сборок. Нажми «Создать сборку» — она сохранится туда автоматически.",
                    "No builds found yet. Click “Create Build” to save one automatically.",
                )
            )

    def delete_build(self, path: Path, name: str) -> None:
        if self._busy:
            return
        box = QMessageBox(self)
        box.setWindowTitle(tr("Удалить сборку", "Delete Build"))
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(tr(f"Удалить сборку «{name}»?", f"Delete build “{name}”?"))
        box.setInformativeText(tr(f"Файл {path.name} будет удалён из папки builds безвозвратно.", f"File {path.name} will be permanently deleted from builds."))
        btn_yes = box.addButton(tr("Удалить", "Delete"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Отмена", "Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is not btn_yes:
            return
        try:
            path.unlink(missing_ok=True)
        except OSError as e:
            self.show_error(tr(f"Не удалось удалить сборку: {e}", f"Failed to delete build: {e}"))
            return
        self._refresh_builds()
        self._refresh_actions()
        self.set_status(tr(f"Сборка «{name}» удалена.", f"Build “{name}” deleted."))

    def _ask_new_pack_name(self, current_name: str) -> str | None:
        text, ok = QInputDialog.getText(self, tr("Переименовать сборку", "Rename Build"), tr("Новое название:", "New name:"), text=current_name)
        if not ok:
            return None
        name = text.strip()
        if not name:
            self.show_error(tr("Название сборки не может быть пустым.", "Build name cannot be empty."))
            return None
        return name if name != current_name else None

    def _apply_pack_rename(self, pack: Pack, path: Path, new_name: str) -> Path:
        pack.name = new_name
        in_builds = path.parent.resolve() == builds_dir().resolve()
        new_path = unique_build_path(new_name) if in_builds else path
        pack.save(new_path)
        if in_builds and new_path.resolve() != path.resolve():
            path.unlink(missing_ok=True)
        return new_path

    def rename_selected_build(self) -> None:
        if self._busy:
            return
        item = self.builds_tree.currentItem()
        if item is None:
            return
        path_str = item.data(0, Qt.ItemDataRole.UserRole)
        if not path_str:
            return
        path = Path(path_str)
        try:
            pack = Pack.load(path)
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.show_error(tr(f"Не удалось прочитать сборку: {e}", f"Failed to read build: {e}"))
            return
        new_name = self._ask_new_pack_name(pack.name)
        if not new_name:
            return
        try:
            self._apply_pack_rename(pack, path, new_name)
        except OSError as e:
            self.show_error(tr(f"Не удалось переименовать сборку: {e}", f"Failed to rename build: {e}"))
            return
        self._refresh_builds()
        self._refresh_actions()
        self.set_status(tr(f"Сборка переименована в «{new_name}».", f"Build renamed to “{new_name}”."))

    def _fill_tree(self) -> None:
        self.tree.clear()
        muted = QColor(TOKENS["fg_muted"])
        for mod in self.pack.mods:
            role_text = tr("выбран", "selected") if mod.explicit else tr("зависимость", "dependency")
            item = QTreeWidgetItem([mod.title or mod.filename, mod.version_number, role_text])
            item.setData(0, Qt.ItemDataRole.UserRole, mod.project_id)
            for column in range(3):
                item.setToolTip(column, f"{mod.filename}\n{mod.version_number}")
                if not mod.explicit:
                    item.setForeground(column, muted)
            self.tree.addTopLevelItem(item)
        self.pack_hint.setText(
            tr(
                "Роль «зависимость»: мод подтянулся сам, он нужен другому моду.",
                "Role “dependency”: added automatically because another mod requires it.",
            )
            if self.pack.mods
            else tr(
                "В сборке пока нет модов. Найди мод справа и добавь.",
                "No mods in this build yet. Search for a mod on the right to add it.",
            )
        )
        self.subtitle.setText(f"{self.pack.game_version} · {self.pack.loader} · {mods_word(len(self.pack.mods))}")
        self._refresh_actions()

    def _focus_search(self) -> None:
        if self.pack is not None and not self._busy:
            self.search.setFocus()
            self.search.selectAll()

    # ---------- фоновые задачи ----------

    def run_task(self, fn, on_done, busy: str = "", quiet: bool = False, with_log: bool = False) -> None:
        """fn выполняется в фоне, on_done(результат) вызывается в главном потоке.

        busy: текст статуса на время работы (кнопки блокируются). quiet: ошибку не показывать.
        """
        task = Task(fn, with_log)
        task.on_done, task.busy, task.quiet = on_done, bool(busy), quiet
        task.outcome.connect(self._on_outcome)
        task.progress.connect(self.set_status)
        task.finished.connect(self._prune_tasks)
        self._tasks.append(task)  # без ссылки Python удалил бы поток прямо во время работы
        if busy:
            self._set_busy(True, busy)
        task.start()

    def _on_outcome(self, task: Task, result, error: str) -> None:
        if task.busy:
            self._set_busy(False)
        if error:
            if not task.quiet:
                self.show_error(error)
            return
        task.on_done(result)

    def _prune_tasks(self) -> None:
        self._tasks = [t for t in self._tasks if not t.isFinished()]

    def closeEvent(self, event) -> None:
        if any(t.isRunning() for t in self._tasks if t.busy):
            self.set_status("Дождись завершения операции, потом закрой окно.", error=True)
            event.ignore()  # закрыть посреди установки значит оставить папку в непонятном состоянии
        else:
            for task in self._tasks:
                task.wait(2000)
            event.accept()

    def _got_versions(self, versions: list[str]) -> None:
        self.versions = versions

    # ---------- сборка: создать, открыть, сохранить ----------

    def show_builds(self) -> None:
        if self._busy:
            return
        self.pack = None
        self.pack_path = None
        self._undo = None
        self.hits = []
        self.results.clear()
        self._refresh()
        self.set_status("")

    def open_selected_build(self, *_) -> None:
        if self._busy:
            return
        item = self.builds_tree.currentItem()
        if item is None:
            return
        path = item.data(0, Qt.ItemDataRole.UserRole)
        if path:
            self._load_pack_path(path)

    def new_pack(self) -> None:
        if self._busy:
            return
        dialog = NewPackDialog(self.versions, self)
        if not dialog.exec():
            return
        name, version, loader = dialog.values()
        path = unique_build_path(name)
        self._open_pack(Pack(name, version, loader), path, save=True)

    def _load_pack_path(self, path: str | Path) -> None:
        try:
            pack = Pack.load(path)
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.show_error(f"Не удалось прочитать сборку: {e}")
            return
        self._open_pack(pack, Path(path))

    def import_pack(self) -> None:
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Импорт сборки", "", PACK_FILTER)
        if not path:
            return
        try:
            imported = import_build(path)
        except (OSError, ValueError, KeyError, TypeError) as e:
            self.show_error(f"Это не файл сборки или он повреждён: {e}")
            return
        self._refresh_builds()  # новый файл самый свежий, поэтому оказывается первым и выбранным
        self._refresh_actions()
        self.set_status(f"Сборка добавлена в список: {imported.stem}.")

    def export_pack(self) -> None:
        if self._busy or self.pack is None:
            return
        suggested = f"{safe_pack_filename(self.pack.name)}.json"
        path, _ = QFileDialog.getSaveFileName(self, "Экспорт сборки", suggested, PACK_FILTER)
        if not path:
            return
        try:
            self.pack.save(path)
        except OSError as e:
            self.show_error(f"Не удалось сохранить файл: {e}")
            return
        self.set_status(f"Сборка сохранена в файл: {path}")

    def start_scan_folder(self) -> None:
        if self._busy:
            return
        folder = QFileDialog.getExistingDirectory(self, "Выбери папку с модами для сканирования", settings.suggested_mods_dir())
        if not folder:
            return
        settings.remember_mods_dir(folder)

        def job():
            imported = scan_folder(folder)
            fill_titles(imported.pack)
            return imported

        self.run_task(job, partial(self._folder_scanned, folder), busy="Сканирую папку с модами…")

    def _folder_scanned(self, folder: str, imported) -> None:
        self.set_status("")
        dialog = ScanFolderDialog(imported, folder, self.versions, self)
        if not dialog.exec():
            return
        name, version, loader = dialog.values()
        imported.pack.name = name
        imported.pack.game_version = version
        imported.pack.loader = loader
        path = unique_build_path(name)
        self._open_pack(imported.pack, path, save=True)

    def _open_pack(self, pack: Pack, path: Path, save: bool = False) -> None:
        self.pack, self.pack_path = pack, path
        self._undo = None
        self.hits = []
        self.results.clear()
        if save:
            self._save()
        self._refresh()
        self.set_status(f"Открыта сборка «{pack.name}».")
        if any(not m.title for m in pack.mods):  # старые файлы сборок без названий модов
            self.run_task(lambda: fill_titles(pack), self._titles_filled, busy="Загружаю названия модов…")

    def _titles_filled(self, changed: bool) -> None:
        if changed:
            self._save()
            self._fill_tree()
        self.set_status("Названия модов загружены.")

    def _save(self) -> None:
        try:
            self.pack.save(self.pack_path)
        except OSError as e:
            self.show_error(f"Не удалось сохранить сборку: {e}")

    # ---------- поиск и добавление ----------

    def do_search(self) -> None:
        text = self.search.text().strip()
        if not text or self.pack is None or self._busy:
            return
        game_version, loader = self.pack.game_version, self.pack.loader
        self.run_task(
            lambda: modrinth.search_mods(text, game_version, loader),
            partial(self._show_hits, text),
            busy=f"Ищу «{text}»…",
        )

    def _show_hits(self, text: str, hits: list[dict]) -> None:
        self.hits = hits
        self.results.clear()
        in_pack = {m.project_id for m in self.pack.mods}
        for hit in hits:
            row = ResultRow(hit, hit["project_id"] in in_pack)
            item = QListWidgetItem()
            item.setSizeHint(row.sizeHint())
            item.setData(Qt.ItemDataRole.AccessibleTextRole, hit["title"])
            self.results.addItem(item)
            self.results.setItemWidget(item, row)
        if hits:
            self.results_info.setText(f"Найдено: {len(hits)}. Выбери мод и нажми «Добавить в сборку» (или Enter).")
            self.results.setCurrentRow(0)
            self.results.setFocus()  # дальше можно работать с клавиатуры: стрелки и Enter
        else:
            pack = self.pack
            self.results_info.setText(
                f"По запросу «{text}» ничего нет под {pack.game_version} · {pack.loader}. "
                "Возможно, мод ещё не вышел на эту версию. Попробуй другое название."
            )
            self.search.setFocus()
        self.set_status("")
        self._refresh_actions()

    def add_selected(self, *_) -> None:
        row = self.results.currentRow()
        if self._busy or self.pack is None or row < 0:
            return
        hit = self.hits[row]
        pid, title = hit["project_id"], hit["title"]
        existing = next((m for m in self.pack.mods if m.project_id == pid), None)
        if existing is not None:
            if existing.explicit:
                self.set_status(f"«{title}» уже в сборке.")
                return
            existing.explicit = True  # мод был только зависимостью, теперь человек выбрал его сам
            existing.title = existing.title or title
            self._save()
            self._fill_tree()
            self._mark_selected_in_pack()
            self.set_status(f"«{title}» теперь выбран тобой, а не только подтянут как зависимость.")
            return
        game_version, loader = self.pack.game_version, self.pack.loader
        have = {m.project_id for m in self.pack.mods}

        def job():
            plan = plan_install(pid, game_version, loader, have)
            if plan.problems:
                return plan, {}, []
            titles = {p: name_of(p) for p in plan.add if p != plan.root}
            titles[plan.root] = title
            return plan, titles, [name_of(p) for p in plan.optional]

        self.run_task(job, partial(self._added, hit), busy=f"Добавляю «{title}»…")

    def _added(self, hit: dict, outcome: tuple) -> None:
        plan, titles, optional = outcome
        title = hit["title"]
        if plan.problems:
            self.show_error(f"Не удалось добавить «{title}»:\n" + "\n".join(f"• {p}" for p in plan.problems))
            return
        self.pack.apply(plan)
        self._undo = None
        for mod in self.pack.mods:
            mod.title = mod.title or titles.get(mod.project_id, "")
        self._save()
        self._fill_tree()
        self._mark_selected_in_pack()
        deps = len(plan.add) - 1
        text = f"Добавлено: «{title}»"
        if deps:
            text += f" и ещё {mods_word(deps)} как зависимости"
        if optional:
            text += f". Необязательные зависимости (можно найти и добавить): {', '.join(optional)}"
        self.set_status(text + ".")

    def _mark_selected_in_pack(self) -> None:
        item = self.results.currentItem()
        if item is not None:
            self.results.itemWidget(item).set_in_pack(True)

    def _refresh_search_marks(self) -> None:
        if self.pack is None:
            return
        in_pack = {m.project_id for m in self.pack.mods}
        for i, hit in enumerate(self.hits):
            item = self.results.item(i)
            if item is not None:
                self.results.itemWidget(item).set_in_pack(hit["project_id"] in in_pack)

    def remove_selected_mod(self) -> None:
        if self._busy or self.pack is None:
            return
        item = self.tree.currentItem()
        if item is None:
            return
        pid = item.data(0, Qt.ItemDataRole.UserRole)
        mod = next((m for m in self.pack.mods if m.project_id == pid), None) if pid else None
        if mod is None:
            return
        if not mod.explicit:
            QMessageBox.information(
                self,
                "Нельзя удалить зависимость",
                f"Мод «{mod.title or mod.filename}» является зависимостью.\n\n"
                "Он был добавлен автоматически, потому что необходим для работы другого мода в сборке. "
                "Удалять зависимости нельзя — иначе основные моды перестанут запускаться.",
            )
            return

        pack = self.pack
        title = mod.title or mod.filename

        def job():
            try:
                return plan_remove(pack, pid), True
            except modrinth.ModrinthError:
                return [pid], False

        self.run_task(job, partial(self._removed, title), busy=f"Проверяю зависимости «{title}»…")

    def _removed(self, title: str, outcome: tuple[list[str], bool]) -> None:
        to_remove, checked_deps = outcome
        before = list(self.pack.mods)
        removed = self.pack.remove_mods(to_remove)
        if not removed:
            self.set_status("")
            return
        self._undo = (self.pack, before, [m.project_id for m in self.pack.mods])
        self._save()
        self._fill_tree()
        self._refresh_search_marks()
        extra = len(removed) - 1
        hint = " Вернуть: Ctrl+Z."
        if extra > 0:
            self.set_status(f"Удалён мод «{title}» и ещё {mods_word(extra)} (неиспользуемые зависимости)." + hint)
        elif not checked_deps:
            self.set_status(f"Удалён мод «{title}» (зависимости не проверены: Modrinth недоступен или вернул неполные данные)." + hint)
        else:
            self.set_status(f"Удалён мод «{title}»." + hint)

    def undo_remove(self) -> None:
        if self._busy or self.pack is None or self._undo is None:
            return
        pack, before, after_ids = self._undo
        if pack is not self.pack or [m.project_id for m in self.pack.mods] != after_ids:
            self._undo = None  # сборка с тех пор менялась: возврат затёр бы чужие изменения
            self._refresh_actions()
            self.set_status("С момента удаления сборка изменилась, вернуть уже нельзя.", error=True)
            return
        self.pack.mods = before
        self._undo = None
        self._save()
        self._fill_tree()
        self._refresh_search_marks()
        self.set_status(f"Возвращено: {mods_word(len(before) - len(after_ids))}.")

    def show_pack_mod_details(self, *_) -> None:
        if self._busy or self.pack is None:
            return
        item = self.tree.currentItem()
        if item is None:
            return
        pid = item.data(0, Qt.ItemDataRole.UserRole)
        if not pid:
            return
        title = item.text(0)
        self.run_task(
            lambda: modrinth.get_project_details(pid),
            partial(self._open_mod_details, pid, False),
            busy=f"Загружаю информацию о «{title}»…",
        )

    def show_search_mod_details(self, *_) -> None:
        row = self.results.currentRow()
        if self._busy or self.pack is None or row < 0:
            return
        hit = self.hits[row]
        pid, title = hit["project_id"], hit["title"]
        self.run_task(
            lambda: modrinth.get_project_details(pid),
            partial(self._open_mod_details, pid, True),
            busy=f"Загружаю информацию о «{title}»…",
        )

    def _open_mod_details(self, pid: str, from_search: bool, details: dict) -> None:
        self.set_status("")
        in_pack = self.pack is not None and any(m.project_id == pid for m in self.pack.mods)
        dialog = ModDetailsDialog(details, in_pack=in_pack, can_add=from_search, parent=self)
        if dialog.exec() and from_search:
            self.add_selected()

    # ---------- перенос на другую версию ----------

    def start_migrate(self) -> None:
        if self._busy or self.pack is None or not self.pack.mods:
            return
        dialog = MigrateDialog(self.pack, self.versions, self)
        if not dialog.exec():
            return
        target, old = dialog.target(), self.pack

        def job():
            result = migrate(old, target)
            fill_titles(result.pack)  # названия новых зависимостей
            return result

        self.run_task(job, partial(self._migrated, old, target), busy=f"Проверяю моды под {target}…")

    def _migrated(self, old: Pack, target: str, result) -> None:
        self.set_status("")
        if not MigrationReport(old, target, result, self).exec():
            return
        path = unique_build_path(result.pack.name)
        self._open_pack(result.pack, path, save=True)

    # ---------- установка в папку ----------

    def start_install(self) -> None:
        if self._busy or self.pack is None or not self.pack.mods:
            return
        folder = QFileDialog.getExistingDirectory(self, "Выбери папку mods нужной сборки лаунчера", settings.suggested_mods_dir())
        if not folder:
            return
        settings.remember_mods_dir(folder)
        pack = self.pack
        self.run_task(
            lambda: plan_sync(pack, folder),
            partial(self._sync_planned, folder),
            busy="Сверяю папку со сборкой…",
        )

    def _sync_planned(self, folder: str, plan) -> None:
        self.set_status("")
        if not SyncPlanDialog(plan, folder, self).exec():
            self.set_status("Ничего не изменено.")
            return
        pack = self.pack

        def job(log):
            return apply_sync(plan, pack, folder, log=log)

        self.run_task(job, self._synced, busy="Устанавливаю…", with_log=True)

    def _synced(self, report) -> None:
        lines = [f"Скачано: {len(report.installed)}", f"Убрано в корзину: {len(report.trashed)}"]
        if report.trashed:
            lines.append("Убранные файлы лежат в подпапке .modmanager-trash внутри папки mods.")
        if report.problems:
            self.show_error("\n".join(lines + ["", "Проблемы:"] + [f"• {p}" for p in report.problems]))
        else:
            self.set_status(" · ".join(lines[:2]))
            QMessageBox.information(self, APP, "\n".join(lines))
