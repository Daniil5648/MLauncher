import tempfile
from pathlib import Path

from core.modrinth import ModrinthError
from core.pack import Mod, Pack
from core.resolver import fill_titles, pick_version, plan_install


def ver(pid, kind="release", deps=()):
    return {
        "id": f"{pid}-v1", "project_id": pid, "version_type": kind, "version_number": "1.0",
        "dependencies": [{"project_id": d, "dependency_type": t} for d, t in deps],
        "files": [{"primary": True, "filename": f"{pid}.jar", "url": f"https://x/{pid}.jar", "hashes": {"sha512": "ab"}}],
    }


# A требует B, B требует A (цикл), C необязательна, X несовместим
DATA = {
    "A": [ver("A", deps=[("B", "required"), ("C", "optional"), ("X", "incompatible")])],
    "B": [ver("B", kind="beta", deps=[("A", "required")])],
}
fake_versions = lambda p, gv, loader: DATA.get(p, [])
fake_project = lambda p: {"title": p}


def plan(project, have=frozenset()):
    return plan_install(project, "1.21.1", "fabric", have, fake_versions, fake_project)


def test_pick_version_prefers_release_over_newer_beta():
    assert pick_version([ver("A", "beta"), ver("A", "release")])["version_type"] == "release"
    assert pick_version([ver("A", "alpha"), ver("A", "beta")])["version_type"] == "beta"
    assert pick_version([]) is None


def test_required_added_cycle_survives_optional_suggested():
    p = plan("A")
    assert set(p.add) == {"A", "B"} and p.root == "A"
    assert p.optional == ["C"] and p.problems == []


def test_already_installed_dependency_is_not_added():
    assert set(plan("A", have={"B"}).add) == {"A"}


def test_missing_mod_gives_readable_problem():
    assert plan("Z").problems == ["Z: нет версии под 1.21.1 / fabric"]


def test_incompatible_with_installed_is_a_problem():
    assert plan("A", have={"X"}).problems == ["A несовместим с X"]


def test_pack_roundtrip_and_explicit_flag():
    pack = Pack("test", "1.21.1", "fabric")
    pack.apply(plan("A"))
    assert {m.project_id: m.explicit for m in pack.mods} == {"A": True, "B": False}
    path = Path(tempfile.mkdtemp()) / "pack.json"
    pack.save(path)
    assert Pack.load(path) == pack


def test_fill_titles_only_for_missing_and_keeps_empty_on_failure():
    a, b, c = (Mod.from_version(ver(x), True) for x in "ABC")
    a.title = "Известный"
    calls = []

    def get_project(p):
        calls.append(p)
        if p == "C":
            raise ModrinthError("нет связи")
        return {"title": "Название " + p}

    pack = Pack("p", "1", "fabric", [a, b, c])
    assert fill_titles(pack, get_project) is True
    assert calls == ["B", "C"] and [m.title for m in pack.mods] == ["Известный", "Название B", ""]
    assert fill_titles(pack, lambda p: {"title": "x"}) is True and pack.mods[2].title == "x"
    assert fill_titles(pack, lambda p: 1 / 0) is False  # всё заполнено: запросов нет


def test_old_pack_file_without_titles_still_loads():
    import json, tempfile
    from pathlib import Path
    path = Path(tempfile.mkdtemp()) / "old.json"
    mod = {"project_id": "A", "version_id": "v", "version_number": "1", "filename": "a.jar",
           "url": "https://cdn.modrinth.com/a.jar", "sha512": "ab", "explicit": True}  # без поля title
    path.write_text(json.dumps({"name": "x", "game_version": "1", "loader": "fabric", "mods": [mod]}), encoding="utf-8")
    assert Pack.load(path).mods[0].title == ""


def test_plan_install_falls_back_when_latest_has_missing_dependency():
    v_new = {**ver("Z", deps=[("KotlinLangForge", "required")]), "id": "Z-new", "version_number": "2.0"}
    v_old = {**ver("Z", deps=[("FLK", "required")]), "id": "Z-old", "version_number": "1.9"}
    versions_map = {
        "Z": [v_new, v_old],
        "FLK": [ver("FLK")],
        "KotlinLangForge": [],  # нет под fabric
    }
    p = plan_install("Z", "26.2", "fabric", frozenset(), lambda pid, gv, ld: versions_map.get(pid, []), fake_project)
    assert p.problems == []
    assert p.add["Z"]["id"] == "Z-old"
    assert "FLK" in p.add
