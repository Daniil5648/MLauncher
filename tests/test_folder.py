import hashlib
import tempfile
from pathlib import Path

from core.folder import TRASH, apply_sync, import_folder, plan_sync
from core.installer import InstallError
from core.pack import Mod, Pack
from tests.test_installer import FakeNet


def sha(data):
    return hashlib.sha512(data).hexdigest()


def version(pid, data, deps=(), game="1.21.1"):
    return {
        "id": pid + "-v", "project_id": pid, "version_number": "1", "version_type": "release",
        "game_versions": [game], "loaders": ["fabric"],
        "dependencies": [{"project_id": d, "dependency_type": "required"} for d in deps],
        "files": [{"primary": True, "filename": pid + ".jar", "url": f"https://cdn.modrinth.com/{pid}.jar",
                   "hashes": {"sha512": sha(data)}}],
    }


def lookup_for(*known):
    """Фальшивый Modrinth: known = (данные файла, версия)."""
    table = {sha(data): v for data, v in known}
    return lambda hashes: {h: table[h] for h in hashes if h in table}


def folder(files):
    path = Path(tempfile.mkdtemp())
    for name, data in files.items():
        (path / name).write_bytes(data)
    return path


def names(path):
    return sorted(p.name for p in path.iterdir() if p.is_file())


# ---------- импорт ----------

def test_import_marks_dependencies_and_lists_unknown():
    d = folder({"a.jar": b"A", "b.jar": b"B", "f.jar": b"F"})
    lookup = lookup_for((b"A", version("A", b"A", deps=["B"])), (b"B", version("B", b"B")))
    res = import_folder(d, "x", "1.21.1", "fabric", lookup)
    assert {m.project_id: m.explicit for m in res.pack.mods} == {"A": True, "B": False}
    assert res.unknown == ["f.jar"] and res.mismatch == []


def test_import_flags_wrong_game_version():
    d = folder({"a.jar": b"A"})
    res = import_folder(d, "x", "1.21.1", "fabric", lookup_for((b"A", version("A", b"A", game="1.21.4"))))
    assert res.mismatch == ["a.jar"]


def test_import_ignores_duplicate_copies():
    d = folder({"a.jar": b"A", "a (копия).jar": b"A"})
    res = import_folder(d, "x", "1.21.1", "fabric", lookup_for((b"A", version("A", b"A"))))
    assert len(res.pack.mods) == 1


def test_missing_folder_raises():
    try:
        import_folder("/no/such/dir", "x", "1.21.1", "fabric", lookup_for())
    except InstallError:
        return
    raise AssertionError("ожидали InstallError")


# ---------- синхронизация ----------

def setup_sync():
    """Сборка: A новой версии (A2) и B. В папке: старая A1, нужная B, чужой мод Z и неопознанный файл."""
    pack = Pack("p", "1.21.1", "fabric", [Mod.from_version(version("A", b"A2"), True), Mod.from_version(version("B", b"B"), True)])
    d = folder({"a_old.jar": b"A1", "b.jar": b"B", "mine.jar": b"M", "unk.jar": b"U"})
    lookup = lookup_for((b"A1", version("A", b"A1")), (b"B", version("B", b"B")), (b"M", version("Z", b"M")),
                        (b"A2", version("A", b"A2")))
    return pack, d, lookup


def test_plan_replaces_only_managed_mods_and_leaves_foreign_alone():
    pack, d, lookup = setup_sync()
    plan = plan_sync(pack, d, lookup)
    assert [m.filename for m in plan.install] == ["A.jar"]
    assert plan.trash == ["a_old.jar"] and plan.keep == ["b.jar"]
    assert plan.foreign == ["mine.jar", "unk.jar"] and plan.conflicts == []


def test_apply_installs_then_moves_old_to_trash_and_is_idempotent():
    pack, d, lookup = setup_sync()
    report = apply_sync(plan_sync(pack, d, lookup), pack, d, FakeNet(b"A2"), log=lambda m: None)
    assert report.installed == ["A.jar"] and report.trashed == ["a_old.jar"] and report.problems == []
    assert names(d) == ["A.jar", "b.jar", "mine.jar", "unk.jar"]
    assert [p.name for p in (d / TRASH).glob("*/a_old.jar")] == ["a_old.jar"]
    again = plan_sync(pack, d, lookup)
    assert again.install == [] and again.trash == []


def test_failed_download_removes_nothing():
    pack, d, lookup = setup_sync()
    report = apply_sync(plan_sync(pack, d, lookup), pack, d, FakeNet(b"evil"), log=lambda m: None)
    assert report.problems and report.trashed == []
    assert "a_old.jar" in names(d) and not (d / TRASH).exists()


def test_name_taken_by_foreign_file_blocks_everything():
    pack, d, lookup = setup_sync()
    pack.mods.append(Mod("Q", "q-v", "1", "mine.jar", "https://cdn.modrinth.com/q.jar", sha(b"Q"), True))
    plan = plan_sync(pack, d, lookup)
    assert plan.conflicts == ["mine.jar"]
    report = apply_sync(plan, pack, d, FakeNet(b"A2"), log=lambda m: None)
    assert report.problems and report.installed == [] and report.trashed == []
    assert names(d) == ["a_old.jar", "b.jar", "mine.jar", "unk.jar"]  # папка не изменилась вообще
    assert (d / "mine.jar").read_bytes() == b"M"
