import tempfile
import time
from pathlib import Path

from core.folder import scan_folder
from core.installer import sha512_of
from core.modrinth import fetch_image
from core.pack import Mod, Pack, list_builds, unique_build_path
from core.resolver import plan_remove


def _mod(pid: str, explicit: bool = True) -> Mod:
    return Mod(pid, f"{pid}-v1", "1.0", f"{pid}.jar", f"https://x/{pid}.jar", "ab", explicit, pid)


def test_unique_build_path_avoids_collisions():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        p1 = unique_build_path("Моя: сборка?", d)
        assert p1 == d / "Моя_ сборка_.json"
        p1.write_text("{}", encoding="utf-8")

        p2 = unique_build_path("Моя: сборка?", d)
        assert p2 == d / "Моя_ сборка_ (2).json"
        p2.write_text("{}", encoding="utf-8")

        p3 = unique_build_path("Моя: сборка?", d)
        assert p3 == d / "Моя_ сборка_ (3).json"


def test_list_builds_reads_and_sorts_valid_packs():
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        older = Pack("Старая", "1.20.1", "fabric", [_mod("A")])
        older.save(d / "older.json")
        (d / "broken.json").write_text("{not valid json", encoding="utf-8")
        time.sleep(0.02)
        newer = Pack("Новая", "1.21.4", "neoforge", [_mod("B"), _mod("C")])
        newer.save(d / "newer.json")

        builds = list_builds(d)
        assert [p.name for _, p in builds] == ["Новая", "Старая"]
        assert [len(p.mods) for _, p in builds] == [2, 1]


def test_remove_mods_removes_only_requested_and_keeps_order():
    pack = Pack("Test", "1.21.4", "fabric", [_mod("A"), _mod("B", explicit=False), _mod("C")])
    removed = pack.remove_mods(["A", "MISSING"])
    assert [m.project_id for m in removed] == ["A"]
    assert [m.project_id for m in pack.mods] == ["B", "C"]


def test_fetch_image_empty_returns_none():
    assert fetch_image(None) is None
    assert fetch_image("") is None


def test_plan_remove_prunes_only_unused_dependencies():
    # A (выбран) -> B (зависимость) -> C (зависимость)
    # D (выбран) -> C (зависимость)
    pack = Pack(
        "Test",
        "1.21.4",
        "fabric",
        [_mod("A", True), _mod("B", False), _mod("C", False), _mod("D", True)],
    )
    fake_versions = lambda ids: [
        {"project_id": "B", "dependencies": [{"project_id": "C", "dependency_type": "required"}]},
        {"project_id": "C", "dependencies": []},
        {"project_id": "D", "dependencies": [{"project_id": "C", "dependency_type": "required"}]},
    ]
    to_remove = plan_remove(pack, "A", fake_versions)
    assert set(to_remove) == {"A", "B"}  # C остаётся, потому что нужна D

    pack.remove_mods(to_remove)
    assert [m.project_id for m in pack.mods] == ["C", "D"]

    # Теперь удаляем D — C больше никому не нужна и тоже удаляется
    to_remove_2 = plan_remove(pack, "D", lambda ids: [{"project_id": "C", "dependencies": []}])
    assert set(to_remove_2) == {"D", "C"}


def test_scan_folder_detects_version_and_loader():
    with tempfile.TemporaryDirectory() as tmp:
        mods_dir = Path(tmp) / "my_pack" / "mods"
        mods_dir.mkdir(parents=True)
        (mods_dir / "sodium.jar").write_bytes(b"jar-sodium")
        (mods_dir / "fabric-api.jar").write_bytes(b"jar-fapi")
        (mods_dir / "unknown.jar").write_bytes(b"jar-unknown")

        h_sod = sha512_of(mods_dir / "sodium.jar")
        h_fapi = sha512_of(mods_dir / "fabric-api.jar")

        def fake_lookup(hashes):
            return {
                h_sod: {
                    "id": "v1",
                    "project_id": "AANobbMI",
                    "version_number": "0.6.13",
                    "game_versions": ["1.21.4", "1.21.3"],
                    "loaders": ["fabric"],
                    "dependencies": [{"project_id": "P7dR8mSH", "dependency_type": "required"}],
                    "files": [{"primary": True, "filename": "sodium.jar", "url": "https://x/s.jar", "hashes": {"sha512": h_sod}}],
                },
                h_fapi: {
                    "id": "v2",
                    "project_id": "P7dR8mSH",
                    "version_number": "0.119.4",
                    "game_versions": ["1.21.4"],
                    "loaders": ["fabric", "quilt"],
                    "dependencies": [],
                    "files": [{"primary": True, "filename": "fabric-api.jar", "url": "https://x/f.jar", "hashes": {"sha512": h_fapi}}],
                },
            }

        res = scan_folder(mods_dir, lookup=fake_lookup)
        assert res.pack.name == "my_pack"
        assert res.pack.game_version == "1.21.4"
        assert res.pack.loader == "fabric"
        assert res.unknown == ["unknown.jar"]
        assert res.mismatch == []
        by_pid = {m.project_id: m for m in res.pack.mods}
        assert by_pid["AANobbMI"].explicit is True
        assert by_pid["P7dR8mSH"].explicit is False
