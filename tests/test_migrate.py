from core.migrate import migrate
from core.pack import Mod, Pack
from tests.test_resolver_pack import ver

fake_project = lambda p: {"title": p}


def old_mod(pid, explicit):
    return Mod(pid, pid + "-old", "0.9", pid + ".jar", "https://cdn.modrinth.com/x.jar", "ab", explicit, title=pid + "!")


def run(old_mods, data):
    old = Pack("Моя", "1", "fabric", old_mods)
    fake_versions = lambda p, gv, loader: data.get((p, gv), [])
    return old, migrate(old, "2", fake_versions, fake_project)


def test_moved_blocked_and_new_dependency():
    data = {
        ("A", "2"): [ver("A", deps=[("B", "required"), ("N", "required")])],
        ("B", "2"): [ver("B")],
        ("N", "2"): [ver("N")],
        ("E", "2"): [ver("E", deps=[("B", "required")])],
        # у C под версию 2 нет ничего
    }
    old, m = run([old_mod("A", True), old_mod("B", False), old_mod("C", True), old_mod("E", True)], data)
    assert {x.project_id for x in m.pack.mods} == {"A", "B", "N", "E"}
    assert m.pack.game_version == "2" and m.pack.name == "Моя (2)"
    assert [x[0] for x in m.moved] == ["A", "E"] and m.moved[0] == ("A", "0.9", "1.0")
    assert m.blocked == [("C", ["C: нет версии под 2 / fabric"])]
    assert m.new_deps == ["N"]
    assert {x.project_id: x.title for x in m.pack.mods} == {"A": "A!", "B": "B!", "N": "", "E": "E!"}
    assert old.game_version == "1" and len(old.mods) == 4  # старая сборка не изменилась


def test_explicit_mod_that_was_already_pulled_as_dependency():
    data = {("A", "2"): [ver("A", deps=[("B", "required")])], ("B", "2"): [ver("B")]}
    _, m = run([old_mod("A", True), old_mod("B", True)], data)
    assert {x.project_id: x.explicit for x in m.pack.mods} == {"A": True, "B": True}
    assert [x[0] for x in m.moved] == ["A", "B"]


def test_blocked_mod_adds_nothing_from_its_dependencies():
    data = {("A", "2"): [ver("A", deps=[("B", "required")])]}  # у B нет версии
    _, m = run([old_mod("A", True), old_mod("B", False)], data)
    assert m.pack.mods == [] and m.blocked[0][0] == "A"


# ---------- объяснения для кнопки «Подробнее» ----------

def with_games(version, *games):
    return dict(version, game_versions=list(games))


def test_explain_mod_without_version_says_which_game_versions_it_has():
    data = {
        ("A", "2"): [ver("A")],
        ("C", None): [with_games(ver("C"), "1.21.4", "1.21.1"), with_games(ver("C"), "1.20.1", "24w14a")],
    }
    _, m = run([old_mod("A", True), old_mod("C", True)], data)
    assert m.explain["C"] == [
        "У мода нет версии под 2 (fabric).",
        "Версии для fabric есть только под: 1.21.4, 1.21.1, 1.20.1, 24w14a.",
    ]
    assert "A" not in m.explain  # перенесённые моды объяснений не требуют


def test_explain_mod_that_never_existed_for_this_loader():
    _, m = run([old_mod("C", True)], {})
    assert m.explain["C"][1].startswith("Для fabric версий нет вовсе")


def test_explain_missing_dependency_names_the_dependency_not_only_the_mod():
    data = {("A", "2"): [ver("A", deps=[("B", "required")])],
            ("B", None): [with_games(ver("B"), "1.19.4")]}
    _, m = run([old_mod("A", True)], data)
    assert m.explain["A"] == [
        "Ему нужен мод «B», но у того нет версии под 2 (fabric).",
        "Версии для fabric есть только под: 1.19.4.",
    ]


def test_explain_many_versions_are_shortened():
    games = [f"1.{n}" for n in range(21, 10, -1)]
    _, m = run([old_mod("C", True)], {("C", None): [with_games(ver("C"), *games)]})
    assert m.explain["C"][1].endswith("и другие.") and m.explain["C"][1].count(",") == 4


def test_explain_incompatibility():
    data = {("A", "2"): [ver("A")], ("E", "2"): [ver("E", deps=[("A", "incompatible")])]}
    _, m = run([old_mod("A", True), old_mod("E", True)], data)
    assert [x[0] for x in m.moved] == ["A"] and m.explain["E"] == ["Он несовместим с модом «A»."]


def test_explain_works_without_network_for_the_hint():
    from core.modrinth import ModrinthError

    def flaky(p, gv, loader):
        if gv is None:
            raise ModrinthError("нет связи")
        return []

    old = Pack("Моя", "1", "fabric", [old_mod("C", True)])
    m = migrate(old, "2", flaky, fake_project)
    assert m.explain["C"] == ["У мода нет версии под 2 (fabric)."]  # основная причина есть, подсказка пропущена
