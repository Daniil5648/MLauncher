"""Работа с папкой mods: опознание файлов по хешу, импорт в сборку, синхронизация со сборкой."""
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from core import modrinth
from core.installer import InstallError, Report, http_open, install, sha512_of
from core.pack import Mod, Pack

TRASH = ".modmanager-trash"  # подпапка внутри mods; игра читает только .jar прямо в mods
KNOWN_LOADERS = ("fabric", "neoforge", "forge", "quilt")


def _jars(mods_dir) -> dict[str, str]:
    """{имя файла: sha512} для всех .jar прямо в папке (подпапки не смотрим)."""
    folder = Path(mods_dir)
    if not folder.is_dir():
        raise InstallError(f"Папка не найдена: {folder}")
    return {p.name: sha512_of(p) for p in sorted(folder.iterdir()) if p.is_file() and p.suffix.lower() == ".jar"}


@dataclass
class Imported:
    pack: Pack
    unknown: list = field(default_factory=list)  # файлы, которых нет на Modrinth
    mismatch: list = field(default_factory=list)  # опознаны, но версия не заявляет эти игру или загрузчик


def _assemble(files: dict[str, str], found: dict, pack: Pack) -> Imported:
    """Раскладывает опознанные файлы в сборку: «выбран» или «зависимость»; неопознанные и не подходящие отдельно."""
    # shortcut: моды, которые требуют друг друга по кругу, оба считаются зависимостями; пользователь поправит в файле сборки
    required = {
        d["project_id"]
        for v in found.values()
        for d in v.get("dependencies", ())
        if d.get("dependency_type") == "required" and d.get("project_id")
    }
    result = Imported(pack)
    seen: set[str] = set()
    for filename, h in files.items():
        v = found.get(h)
        if v is None:
            result.unknown.append(filename)
        elif h not in seen:  # вторая копия того же файла не нужна
            seen.add(h)
            if (pack.game_version and pack.game_version not in v.get("game_versions", ())) or (
                pack.loader and pack.loader not in v.get("loaders", ())
            ):
                result.mismatch.append(filename)
            result.pack.mods.append(Mod.from_version(v, v["project_id"] not in required, h))
    return result


def import_folder(mods_dir, name: str, game_version: str, loader: str, lookup=modrinth.versions_by_hashes) -> Imported:
    """Собирает сборку из того, что лежит в папке, с версией и загрузчиком, которые указал человек. Файлы не меняет."""
    files = _jars(mods_dir)
    return _assemble(files, lookup(list(files.values())), Pack(name, game_version, loader))


def version_key(ver: str) -> tuple:
    """Для сравнения версий игры: релизы (1.21.4) выше снапшотов (24w14a, 26.2-snapshot-1), дальше по числам."""
    return (bool(re.fullmatch(r"\d+(?:\.\d+)*", ver)), tuple(int(part) for part in re.findall(r"\d+", ver)))


def _pack_name_from_folder(folder: Path) -> str:
    """Имя сборки по пути к mods: пропускаем служебные папки (mods, minecraft, .minecraft) и берём имя сборки выше."""
    current = folder
    while current.parent != current and current.name.lower() in ("mods", "minecraft", ".minecraft"):
        current = current.parent
    if current == Path.home() or current.name.lower() in ("", "roaming", "appdata", "application support", "share"):
        return "Minecraft"  # основная папка игры: имени сборки в пути нет
    return current.name


def scan_folder(mods_dir, name: str | None = None, lookup=modrinth.versions_by_hashes) -> Imported:
    """Сканирует папку mods и сам определяет версию игры и загрузчик по найденным модам."""
    folder = Path(mods_dir)
    files = _jars(folder)
    if not files:
        raise InstallError(f"В папке нет .jar файлов: {folder}")

    found = lookup(list(files.values()))
    unique_versions = list({v["id"]: v for v in found.values()}.values())

    loader_counts: Counter[str] = Counter()
    version_counts: Counter[str] = Counter()
    for v in unique_versions:
        loaders = [l for l in v.get("loaders", ()) if l in KNOWN_LOADERS] or list(v.get("loaders", ()))
        for l in set(loaders):
            loader_counts[l] += 1
        for gv in set(v.get("game_versions", ())):
            version_counts[gv] += 1

    detected_loader = (
        max(loader_counts, key=lambda l: (loader_counts[l], -(KNOWN_LOADERS.index(l) if l in KNOWN_LOADERS else 99)))
        if loader_counts
        else ""
    )
    detected_version = (
        max(version_counts, key=lambda gv: (version_counts[gv], version_key(gv))) if version_counts else ""
    )
    return _assemble(files, found, Pack(name or _pack_name_from_folder(folder), detected_version, detected_loader))


@dataclass
class SyncPlan:
    install: list = field(default_factory=list)  # Mod: нужно скачать
    trash: list = field(default_factory=list)  # имена файлов: другие версии модов из сборки, уйдут в корзину
    keep: list = field(default_factory=list)  # уже на месте, хеш совпал
    foreign: list = field(default_factory=list)  # не из сборки или не опознаны: не трогаем
    conflicts: list = field(default_factory=list)  # имя файла из сборки занято чужим файлом


def plan_sync(pack: Pack, mods_dir, lookup=modrinth.versions_by_hashes) -> SyncPlan:
    """Что нужно сделать с папкой, чтобы она соответствовала сборке. Ничего не меняет."""
    files = _jars(mods_dir)
    by_hash = {m.sha512.lower(): m for m in pack.mods}
    plan = SyncPlan(keep=[fn for fn, h in files.items() if h in by_hash])
    unresolved = {fn: h for fn, h in files.items() if h not in by_hash}
    found = lookup(list(unresolved.values())) if unresolved else {}
    managed = {m.project_id for m in pack.mods}
    for fn, h in unresolved.items():
        # убираем только то, что опознано как другая версия мода из сборки; всё остальное не наше
        v = found.get(h)
        (plan.trash if v and v["project_id"] in managed else plan.foreign).append(fn)
    have = set(files.values())
    for m in pack.mods:
        if m.sha512.lower() in have:
            continue
        if m.filename in files and m.filename not in plan.trash:
            plan.conflicts.append(m.filename)
        else:
            plan.install.append(m)
    return plan


def apply_sync(plan: SyncPlan, pack: Pack, mods_dir, open_url=http_open, log=print) -> Report:
    """Скачивает недостающее, потом убирает старые версии в корзину. При любой ошибке ничего не убирает."""
    if plan.conflicts:  # до скачивания: иначе рядом окажутся и новые, и старые версии
        return Report(problems=[f"{name}: имя занято другим файлом, ничего не менял" for name in plan.conflicts])
    report = install(Pack(pack.name, pack.game_version, pack.loader, plan.install), mods_dir, open_url, log)
    if report.problems:
        report.problems.append("Старые версии не убраны. Исправь причину и запусти синхронизацию ещё раз.")
        return report
    if plan.trash:
        trash = Path(mods_dir) / TRASH / datetime.now().strftime("%Y%m%d-%H%M%S")
        trash.mkdir(parents=True, exist_ok=True)
        for name in plan.trash:
            shutil.move(Path(mods_dir) / name, trash / name)
            report.trashed.append(name)
    return report
