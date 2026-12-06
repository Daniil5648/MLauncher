"""Скачивание модов сборки в папку mods с проверкой хеша."""
import hashlib
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from core.config import USER_AGENT

# Файл сборки можно будет передавать другим людям, поэтому ссылкам из него не верим на слово.
ALLOWED_URL_PREFIX = "https://cdn.modrinth.com/"
CHUNK = 1 << 16


class InstallError(Exception):
    pass


@dataclass
class Report:
    installed: list = field(default_factory=list)  # скачано сейчас
    skipped: list = field(default_factory=list)  # уже лежали, хеш совпал
    problems: list = field(default_factory=list)  # тексты для человека
    trashed: list = field(default_factory=list)  # убрано в корзину (при синхронизации)


def http_open(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=30)


def sha512_of(path) -> str:
    h = hashlib.sha512()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _download(url: str, dest: Path, expected: str, open_url) -> None:
    """Качает во временный .part, сверяет хеш и только потом кладёт на место."""
    part = dest.with_name(dest.name + ".part")
    h = hashlib.sha512()
    try:
        with open_url(url) as resp, open(part, "wb") as out:
            for chunk in iter(lambda: resp.read(CHUNK), b""):
                h.update(chunk)
                out.write(chunk)
        if h.hexdigest() != expected.lower():
            raise InstallError("хеш не совпал: файл повреждён или подменён")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def install(pack, mods_dir, open_url=http_open, log=print) -> Report:
    """Кладёт моды сборки в mods_dir. Чужие файлы не трогает и не удаляет; одна ошибка не прерывает остальные."""
    mods_dir = Path(mods_dir)
    if not mods_dir.is_dir():  # не создаём: опечатка в пути не должна плодить папки
        raise InstallError(f"Папка не найдена: {mods_dir}")
    report = Report()
    for mod in pack.mods:
        name = mod.filename
        try:
            if any(c in name for c in "/\\:") or not name.endswith(".jar"):
                raise InstallError("недопустимое имя файла")
            if not mod.url.startswith(ALLOWED_URL_PREFIX):
                raise InstallError("ссылка не с cdn.modrinth.com")
            dest = mods_dir / name
            if dest.exists():
                if sha512_of(dest) != mod.sha512.lower():
                    raise InstallError("файл с таким именем уже есть, но он другой; не трогаю")
                report.skipped.append(name)
                continue
            log(f"Скачиваю {name}...")
            _download(mod.url, dest, mod.sha512, open_url)
            report.installed.append(name)
        except (InstallError, OSError) as e:
            report.problems.append(f"{name}: {e}")
    return report
