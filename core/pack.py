"""Сборка: версия игры, загрузчик и список модов. Хранится в обычном JSON-файле."""
import json
import os
import re
import shutil
from dataclasses import asdict, dataclass, field
from pathlib import Path

from core.settings import ENV_HOME, data_dir

LEGACY_BUILDS_DIR = Path(__file__).resolve().parent.parent / "builds"  # первые версии хранили сборки рядом с кодом


def _legacy_builds_dirs() -> list[Path]:
    """Старые места сборок: рядом с кодом и %APPDATA%\\MLauncher\\builds (промежуточная версия)."""
    appdata = os.environ.get("APPDATA")
    return [LEGACY_BUILDS_DIR] + ([Path(appdata) / "MLauncher" / "builds"] if appdata else [])


def builds_dir() -> Path:
    """Папка сборок: builds внутри папки данных программы (см. core.settings).

    Не рядом с кодом: так сборки переживают обновление программы и не пропадают из временной папки PyInstaller.
    При первом создании копирует сюда сборки из старых мест; оригиналы остаются на месте.
    """
    folder = data_dir() / "builds"
    if not folder.exists():
        folder.mkdir(parents=True)
        if not os.environ.get(ENV_HOME):  # в портативном режиме и в тестах чужие сборки не подтягиваем
            for legacy in _legacy_builds_dirs():
                for old in legacy.glob("*.json") if legacy.is_dir() else ():
                    if not (folder / old.name).exists():
                        shutil.copy2(old, folder / old.name)
    return folder


def safe_pack_filename(name: str) -> str:
    """Название сборки -> имя файла, допустимое в Windows."""
    return re.sub(r'[<>:"/\\|?*]', "_", name).strip(" .") or "сборка"


def unique_build_path(name: str, directory: Path | None = None) -> Path:
    """Возвращает свободный путь `<name>.json` (или `<name> (2).json`, …) в папке сборок."""
    folder = directory if directory is not None else builds_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stem = safe_pack_filename(name)
    candidate = folder / f"{stem}.json"
    index = 2
    while candidate.exists():
        candidate = folder / f"{stem} ({index}).json"
        index += 1
    return candidate


def import_build(source, directory: Path | None = None) -> Path:
    """Добавляет сборку из чужого файла в папку сборок под свободным именем.

    Файл читается и сохраняется заново: мусор вместо сборки отклоняется здесь
    (OSError, ValueError, KeyError или TypeError, как у Pack.load), а формат приводится к текущему.
    """
    pack = Pack.load(source)
    path = unique_build_path(pack.name, directory)
    pack.save(path)
    return path


def list_builds(directory: Path | None = None) -> list[tuple[Path, "Pack"]]:
    """Читает все корректные сборки из папки `builds`, отсортированные от новых к старым."""
    folder = directory if directory is not None else builds_dir()
    if not folder.exists():
        return []
    files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    builds: list[tuple[Path, Pack]] = []
    for path in files:
        try:
            builds.append((path, Pack.load(path)))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return builds


@dataclass
class Mod:
    project_id: str
    version_id: str
    version_number: str
    filename: str
    url: str
    sha512: str
    explicit: bool  # True: человек выбрал сам; False: подтянулся как зависимость
    title: str = ""  # читаемое название; у старых файлов сборок его нет, подгружается отдельно

    @classmethod
    def from_version(cls, v: dict, explicit: bool, file_hash: str | None = None) -> "Mod":
        """file_hash: взять тот файл версии, у которого такой sha512 (иначе основной)."""
        f = next((f for f in v["files"] if f["hashes"]["sha512"] == file_hash), None) or next(
            (f for f in v["files"] if f["primary"]), v["files"][0]
        )
        return cls(v["project_id"], v["id"], v["version_number"], f["filename"], f["url"], f["hashes"]["sha512"], explicit)


@dataclass
class Pack:
    name: str
    game_version: str
    loader: str
    mods: list[Mod] = field(default_factory=list)

    def apply(self, plan) -> None:
        """Добавляет в сборку то, что решил добавить resolver.plan_install. Проблемы проверяет вызывающий."""
        for pid, version in plan.add.items():
            self.mods.append(Mod.from_version(version, explicit=(pid == plan.root)))

    def remove_mods(self, project_ids: list[str] | set[str]) -> list[Mod]:
        """Удаляет указанные моды (используется вместе с resolver.plan_remove для очистки ненужных зависимостей)."""
        targets = set(project_ids)
        removed = [m for m in self.mods if m.project_id in targets]
        self.mods = [m for m in self.mods if m.project_id not in targets]
        return removed

    def save(self, path) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path) -> "Pack":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**{**data, "mods": [Mod(**m) for m in data["mods"]]})
