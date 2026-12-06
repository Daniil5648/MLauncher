"""Разбор зависимостей: что нужно скачать, чтобы мод заработал."""
from dataclasses import dataclass, field

from core import modrinth


def ordered_versions(versions: list[dict]) -> list[dict]:
    """Сортирует версии: сначала релизы, потом беты, потом альфы (внутри группы — как в API, новые первыми)."""
    return [v for kind in ("release", "beta", "alpha") for v in versions if v["version_type"] == kind]


def pick_version(versions: list[dict]) -> dict | None:
    """Из списка версий (новые первыми) берёт новейший релиз, а если релизов нет, бету, потом альфу."""
    ordered = ordered_versions(versions)
    return ordered[0] if ordered else None


@dataclass
class Plan:
    root: str | None = None  # project_id мода, который выбрал человек
    add: dict = field(default_factory=dict)  # project_id -> версия (dict из API)
    optional: list = field(default_factory=list)  # project_id необязательных зависимостей
    problems: list = field(default_factory=list)  # тексты для человека; если не пусто, ставить нельзя
    missing: list = field(default_factory=list)  # project_id модов, у которых нет версии под нужную игру и загрузчик
    conflicts: list = field(default_factory=list)  # (project_id, project_id) пары несовместимых модов


def name_of(project: str, get_project=modrinth.get_project) -> str:
    """Читаемое название мода; если запрос не удался, возвращает как есть (id или slug)."""
    try:
        return get_project(project)["title"]
    except modrinth.ModrinthError:
        return project


def fill_titles(pack, get_project=modrinth.get_project) -> bool:
    """Дописывает названия модам, у которых их ещё нет. True, если что-то изменилось."""
    changed = False
    for mod in pack.mods:
        if not mod.title:
            title = name_of(mod.project_id, get_project)
            if title != mod.project_id:  # name_of при ошибке возвращает id: пустое название не затираем
                mod.title = title
                changed = True
    return changed


def _plan_from_root(
    root_version: dict,
    game_version: str,
    loader: str,
    have,
    get_versions,
    get_project,
) -> Plan:
    plan = Plan(root=root_version["project_id"])
    plan.add[root_version["project_id"]] = root_version
    queue: list[str] = []

    def _enqueue_deps(version: dict) -> None:
        for dep in version["dependencies"]:
            dep_id = dep["project_id"]
            if dep_id is None:
                continue
            if dep["dependency_type"] == "required":
                queue.append(dep_id)
            elif dep["dependency_type"] == "optional" and dep_id not in have and dep_id not in plan.optional:
                plan.optional.append(dep_id)

    _enqueue_deps(root_version)
    while queue:
        proj = queue.pop()
        if proj in have or proj in plan.add:
            continue
        version = pick_version(get_versions(proj, game_version, loader))
        if version is None:
            plan.problems.append(f"{name_of(proj, get_project)}: нет версии под {game_version} / {loader}")
            plan.missing.append(proj)
            continue
        pid = version["project_id"]
        if pid in have or pid in plan.add:  # root мог прийти как slug
            continue
        plan.add[pid] = version
        _enqueue_deps(version)

    # shortcut: проверяем только несовместимости, объявленные новыми модами; а те, что объявлены
    # модами из сборки против новых, нет (у Mod нет списка зависимостей); добавить вместе с обновлением
    for pid, version in plan.add.items():
        for dep in version["dependencies"]:
            if dep["dependency_type"] == "incompatible" and (dep["project_id"] in have or dep["project_id"] in plan.add):
                plan.problems.append(
                    f"{name_of(pid, get_project)} несовместим с {name_of(dep['project_id'], get_project)}"
                )
                plan.conflicts.append((pid, dep["project_id"]))
    return plan


def plan_install(
    project: str,
    game_version: str,
    loader: str,
    have=frozenset(),
    get_versions=modrinth.get_versions,
    get_project=modrinth.get_project,
) -> Plan:
    """Что надо добавить в сборку, чтобы поставить мод `project` вместе с обязательными зависимостями.

    have: project_id модов, которые в сборке уже есть.
    """
    candidates = ordered_versions(get_versions(project, game_version, loader))
    if not candidates:
        plan = Plan()
        plan.problems.append(f"{name_of(project, get_project)}: нет версии под {game_version} / {loader}")
        plan.missing.append(project)
        return plan

    first_pid = candidates[0]["project_id"]
    if project in have or first_pid in have:
        return Plan()

    first_plan = _plan_from_root(candidates[0], game_version, loader, have, get_versions, get_project)
    if not first_plan.problems:
        return first_plan

    # Если у самой новой версии мода сломана или отсутствует зависимость (например, чужой загрузчик в метаданных),
    # пробуем следующие подходящие версии этого же мода.
    for candidate in candidates[1:5]:
        fallback = _plan_from_root(candidate, game_version, loader, have, get_versions, get_project)
        if not fallback.problems:
            return fallback

    return first_plan


def plan_remove(
    pack,
    project_id: str,
    get_versions_by_ids=modrinth.get_versions_by_ids,
) -> list[str]:
    """Возвращает список project_id к удалению: сам мод + зависимости (explicit=False), которые больше никому не нужны."""
    remaining = [m for m in pack.mods if m.project_id != project_id]
    deps_in_pack = [m for m in remaining if not m.explicit]
    if not deps_in_pack:
        return [project_id]

    versions = get_versions_by_ids([m.version_id for m in remaining])
    returned = {v["project_id"] for v in versions}
    lost = [m.project_id for m in remaining if m.project_id not in returned]
    if lost:  # версию могли удалить на Modrinth; без неё не узнать, что нужно этому моду, и мы удалили бы чужую библиотеку
        raise modrinth.ModrinthError(f"Modrinth не вернул данные о версиях: {', '.join(lost)}")
    deps_of: dict[str, set[str]] = {}
    for v in versions:
        deps_of[v["project_id"]] = {
            d["project_id"]
            for d in v.get("dependencies", ())
            if d.get("dependency_type") == "required" and d.get("project_id")
        }

    roots = [m.project_id for m in remaining if m.explicit]
    needed = set(roots)
    queue = list(roots)
    while queue:
        pid = queue.pop()
        for dep_id in deps_of.get(pid, ()):
            if dep_id not in needed:
                needed.add(dep_id)
                queue.append(dep_id)

    unused = [m.project_id for m in deps_in_pack if m.project_id not in needed]
    return [project_id] + unused
