"""Тесты папки данных .mloader, config.json и запоминания последней папки mods."""
import os
import tempfile
from pathlib import Path

from core import settings


class env:
    """Временно меняет переменные окружения и возвращает прежние значения."""

    def __init__(self, **values):
        self.values, self.saved = values, {}

    def __enter__(self):
        for key, value in self.values.items():
            self.saved[key] = os.environ.get(key)
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = str(value)

    def __exit__(self, *exc):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def home(tmp):
    """Изолированная папка данных: настройки теста не трогают настоящий профиль."""
    return env(**{settings.ENV_HOME: Path(tmp) / "home"})


def test_data_dir_is_mloader_under_appdata_or_home():
    with tempfile.TemporaryDirectory() as tmp:
        with env(**{settings.ENV_HOME: None, "APPDATA": Path(tmp) / "appdata"}):
            assert settings.data_dir() == Path(tmp) / "appdata" / ".mloader" and settings.data_dir().is_dir()
        with env(**{settings.ENV_HOME: None, "APPDATA": None, "HOME": Path(tmp) / "h", "USERPROFILE": Path(tmp) / "h"}):
            assert settings.data_dir() == Path(tmp) / "h" / ".mloader"  # не Windows: домашняя папка


def test_config_keeps_other_keys_and_leaves_no_temp_file():
    with tempfile.TemporaryDirectory() as tmp, home(tmp):
        settings.set_value("a", 1)
        settings.set_value("b", "Кириллица")
        settings.set_value("a", 2)
        assert settings.load() == {"a": 2, "b": "Кириллица"}
        assert "Кириллица" in settings.config_path().read_text(encoding="utf-8")  # читаемо, без \uXXXX
        assert [p.name for p in settings.data_dir().iterdir()] == ["config.json"]


def test_broken_or_foreign_config_is_ignored_and_then_repaired():
    with tempfile.TemporaryDirectory() as tmp, home(tmp):
        for garbage in ("{не json", "[1, 2]", "", '"строка"'):
            settings.config_path().write_text(garbage, encoding="utf-8")
            assert settings.load() == {} and settings.last_mods_dir() == ""
        settings.set_value("last_mods_dir", str(tmp))  # следующая запись чинит файл
        assert settings.load() == {"last_mods_dir": str(tmp)}


def test_last_mods_dir_falls_back_to_nearest_existing_parent():
    with tempfile.TemporaryDirectory() as tmp, home(tmp):
        mods = Path(tmp) / "games" / "pack" / "mods"
        mods.mkdir(parents=True)
        settings.remember_mods_dir(mods)
        assert settings.last_mods_dir() == str(mods)
        mods.rmdir()
        assert settings.last_mods_dir() == str(Path(tmp) / "games" / "pack")  # папку удалили: открываем выше
        settings.remember_mods_dir(Path(tmp) / "нет" / "такой" / "папки")
        assert settings.last_mods_dir() == str(Path(tmp))  # дошли до существующей; корень диска не предлагаем


def test_remember_never_raises_when_config_cannot_be_written():
    with tempfile.TemporaryDirectory() as tmp, home(tmp):
        settings.config_path().mkdir()  # вместо файла папка: записать нельзя
        settings.remember_mods_dir(tmp)  # не должно упасть
        assert settings.last_mods_dir() == ""


def test_suggested_dir_prefers_last_choice_then_minecraft_folder():
    with tempfile.TemporaryDirectory() as tmp, home(tmp), env(APPDATA=Path(tmp) / "appdata"):
        assert settings.suggested_mods_dir() == ""  # ничего нет
        minecraft = Path(tmp) / "appdata" / ".minecraft"
        minecraft.mkdir(parents=True)
        assert settings.suggested_mods_dir() == str(minecraft)
        (minecraft / "mods").mkdir()
        assert settings.suggested_mods_dir() == str(minecraft / "mods")
        mine = Path(tmp) / "instances" / "my" / "mods"
        mine.mkdir(parents=True)
        settings.remember_mods_dir(mine)
        assert settings.suggested_mods_dir() == str(mine)  # свой выбор важнее подсказки
