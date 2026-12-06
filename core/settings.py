"""Данные программы в профиле пользователя: папка .mloader с config.json и сборками (builds).

Название проекта пока не выбрано: имя папки и переменной окружения меняются только здесь.
"""
import json
import os
from pathlib import Path

APP_DIR_NAME = ".mloader"
ENV_HOME = "MLOADER_HOME"  # переопределяет папку данных целиком (портативный режим, тесты)


def data_dir() -> Path:
    """%APPDATA%\\.mloader на Windows, ~/.mloader на остальных системах. Создаётся при первом обращении."""
    override = os.environ.get(ENV_HOME)
    if override:
        folder = Path(override)
    else:
        folder = Path(os.environ.get("APPDATA") or Path.home()) / APP_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def config_path() -> Path:
    return data_dir() / "config.json"


def load() -> dict:
    """Читает config.json. Нет файла или он повреждён: пустые настройки, программа из-за них не падает."""
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def get(key: str, default=None):
    return load().get(key, default)


def set_value(key: str, value) -> None:
    """Меняет одно значение, остальные не трогает. Пишет через временный файл: обрыв не оставит половину config.json."""
    data = load()
    data[key] = value
    path = config_path()
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def last_mods_dir() -> str:
    """Папка mods, которую человек выбирал в прошлый раз. Если её уже нет, ближайшая существующая выше. Пусто: не запомнено."""
    value = get("last_mods_dir")
    if not isinstance(value, str) or not value:
        return ""
    path = Path(value)
    for candidate in (path, *path.parents):
        if candidate.parent == candidate:  # корень диска как стартовая папка бесполезен
            break
        if candidate.is_dir():
            return str(candidate)
    return ""


def remember_mods_dir(path) -> None:
    """Запоминает выбранную папку mods. Это удобство, а не данные: если записать не вышло, молча продолжаем."""
    try:
        set_value("last_mods_dir", str(path))
    except OSError:
        pass


def suggested_mods_dir() -> str:
    """С какой папки открывать выбор папки mods: прошлый выбор, иначе mods или сама .minecraft, иначе пусто."""
    last = last_mods_dir()
    if last:
        return last
    base = Path(os.environ.get("APPDATA") or Path.home()) / ".minecraft"
    for candidate in (base / "mods", base):
        if candidate.is_dir():
            return str(candidate)
    return ""
