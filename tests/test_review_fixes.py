"""Тесты на правки после разбора: папка сборок, импорт, защита plan_remove, картинки, определение версии и имени."""
import io
import os
import tempfile
from pathlib import Path

import core.pack as pack_module
from core import modrinth
from core.folder import _pack_name_from_folder, version_key, scan_folder
from core.installer import sha512_of
from core.modrinth import ModrinthError
from core.pack import Mod, Pack, builds_dir, import_build, list_builds
from core.resolver import plan_remove


def _mod(pid, explicit=True):
    return Mod(pid, f"{pid}-v1", "1.0", f"{pid}.jar", f"https://cdn.modrinth.com/{pid}.jar", "ab", explicit, pid)


class env:
    """Временно меняет переменные окружения и константы модуля; всё возвращает обратно."""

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


# ---------- папка сборок ----------

def test_builds_dir_lives_in_mloader_folder_and_copies_legacy_builds_once():
    with tempfile.TemporaryDirectory() as tmp:
        code_builds = Path(tmp) / "code" / "builds"  # первые версии: рядом с кодом
        code_builds.mkdir(parents=True)
        Pack("Из кода", "1.21.1", "fabric", [_mod("A")]).save(code_builds / "from_code.json")
        appdata = Path(tmp) / "appdata"
        middle = appdata / "MLauncher" / "builds"  # промежуточная версия
        middle.mkdir(parents=True)
        Pack("Промежуточная", "1.21.1", "fabric", [_mod("B")]).save(middle / "middle.json")
        real_legacy = pack_module.LEGACY_BUILDS_DIR
        pack_module.LEGACY_BUILDS_DIR = code_builds
        try:
            with env(MLOADER_HOME=None, APPDATA=appdata):
                folder = builds_dir()
                assert folder == appdata / ".mloader" / "builds"
                assert sorted(p.name for p, _ in list_builds(folder)) == ["from_code.json", "middle.json"]
                assert (code_builds / "from_code.json").exists() and (middle / "middle.json").exists()  # оригиналы целы
                (folder / "middle.json").unlink()
                builds_dir()  # папка уже есть: второй раз ничего не копируется
                assert sorted(p.name for p, _ in list_builds(folder)) == ["from_code.json"]
        finally:
            pack_module.LEGACY_BUILDS_DIR = real_legacy


def test_portable_mode_uses_mloader_home_and_ignores_legacy_builds():
    with tempfile.TemporaryDirectory() as tmp:
        legacy = Path(tmp) / "code" / "builds"
        legacy.mkdir(parents=True)
        Pack("Чужая", "1.21.1", "fabric", [_mod("A")]).save(legacy / "x.json")
        real_legacy = pack_module.LEGACY_BUILDS_DIR
        pack_module.LEGACY_BUILDS_DIR = legacy
        try:
            with env(MLOADER_HOME=Path(tmp) / "portable"):
                assert builds_dir() == Path(tmp) / "portable" / "builds"
                assert list(builds_dir().glob("*.json")) == []
        finally:
            pack_module.LEGACY_BUILDS_DIR = real_legacy


# ---------- импорт файла сборки ----------

def test_import_build_copies_under_free_name_and_rejects_garbage():
    with tempfile.TemporaryDirectory() as tmp:
        folder, src = Path(tmp) / "builds", Path(tmp) / "friend.json"
        Pack("Друга", "1.21.4", "fabric", [_mod("A")]).save(src)
        first, second = import_build(src, folder), import_build(src, folder)
        assert first.name == "Друга.json" and second.name == "Друга (2).json"
        assert Pack.load(first).mods[0].project_id == "A"
        for bad in ("{не json", "[1, 2]", '{"name": "x"}'):
            src.write_text(bad, encoding="utf-8")
            try:
                import_build(src, folder)
            except (ValueError, KeyError, TypeError):
                continue
            raise AssertionError(f"принят мусор: {bad}")
        assert len(list(folder.glob("*.json"))) == 2  # от мусора файлов не появилось


# ---------- plan_remove ----------

def test_plan_remove_refuses_to_guess_when_modrinth_data_is_incomplete():
    # A (выбран) -> L (библиотека); удаляем B. Версию A Modrinth не вернул (автор удалил), поэтому L удалять нельзя.
    pack = Pack("t", "1.21.4", "fabric", [_mod("A"), _mod("B"), _mod("L", explicit=False)])
    returned = lambda ids: [{"project_id": "B", "dependencies": []}, {"project_id": "L", "dependencies": []}]
    try:
        plan_remove(pack, "B", returned)
    except ModrinthError as e:
        assert "A" in str(e)
        return
    raise AssertionError("ожидали ModrinthError")


# ---------- картинки ----------

class _Resp(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_fetch_image_skips_oversized_files_and_network_errors():
    real = modrinth.urllib.request.urlopen
    try:
        modrinth.urllib.request.urlopen = lambda req, timeout=0: _Resp(b"x" * (modrinth.MAX_IMAGE_BYTES + 5))
        assert modrinth.fetch_image("https://cdn.modrinth.com/big.png") is None
        modrinth.urllib.request.urlopen = lambda req, timeout=0: _Resp(b"png")
        assert modrinth.fetch_image("https://cdn.modrinth.com/ok.png") == b"png"

        def boom(req, timeout=0):
            raise OSError("нет сети")

        modrinth.urllib.request.urlopen = boom
        assert modrinth.fetch_image("https://cdn.modrinth.com/x.png") is None
    finally:
        modrinth.urllib.request.urlopen = real


def test_gallery_prefers_processed_url_over_original():
    real_project, real_fetch = modrinth.get_project, modrinth.fetch_image
    asked = []
    try:
        modrinth.get_project = lambda p: {"icon_url": None, "gallery": [{"url": "https://c/small.webp", "raw_url": "https://c/huge.png", "ordering": 0}]}
        modrinth.fetch_image = lambda url, timeout=8: (asked.append(url) or b"img") if url else None  # иконки нет: запроса нет
        details = modrinth.get_project_details("sodium")
        assert asked == ["https://c/small.webp"] and len(details["gallery"]) == 1
    finally:
        modrinth.get_project, modrinth.fetch_image = real_project, real_fetch


# ---------- определение версии и имени при сканировании ----------

def test_release_beats_snapshot_on_equal_votes():
    assert version_key("1.21.4") > version_key("24w14a") and version_key("26.2") > version_key("26.2-snapshot-1")
    assert version_key("1.21.4") > version_key("1.21.3") and version_key("26.2") > version_key("1.21.9")


def test_scan_folder_prefers_release_when_snapshot_ties():
    with tempfile.TemporaryDirectory() as tmp:
        mods = Path(tmp) / "pack" / "mods"
        mods.mkdir(parents=True)
        (mods / "a.jar").write_bytes(b"a")
        h = sha512_of(mods / "a.jar")
        version = {"id": "v", "project_id": "A", "version_number": "1", "game_versions": ["24w14a", "1.21.4"], "loaders": ["fabric"],
                   "dependencies": [], "files": [{"primary": True, "filename": "a.jar", "url": "https://x/a.jar", "hashes": {"sha512": h}}]}
        assert scan_folder(mods, lookup=lambda hashes: {h: version}).pack.game_version == "1.21.4"


def test_pack_name_skips_launcher_service_folders():
    assert _pack_name_from_folder(Path("/home/u/.local/share/PrismLauncher/instances/Моя сборка/minecraft/mods")) == "Моя сборка"
    assert _pack_name_from_folder(Path("/x/Instances/CurseForgePack/mods")) == "CurseForgePack"
    assert _pack_name_from_folder(Path("C:/Users/u/AppData/Roaming/.minecraft/mods")) == "Minecraft"
    assert _pack_name_from_folder(Path("/Users/u/Library/Application Support/minecraft/mods")) == "Minecraft"
