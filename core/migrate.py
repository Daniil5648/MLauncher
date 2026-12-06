"""Перенос сборки на другую версию игры. Старую сборку не меняет, возвращает новую."""
from dataclasses import dataclass, field

from core import modrinth
from core.folder import version_key
from core.pack import Pack
from core.resolver import name_of, plan_install


@dataclass
class Migration:
    pack: Pack  # новая сборка из тех модов, которые удалось перенести
    moved: list = field(default_factory=list)  # (project_id, старая версия, новая версия) выбранных модов
    blocked: list = field(default_factory=list)  # (project_id, [причины]) выбранных модов, которые не перенеслись
    new_deps: list = field(default_factory=list)  # project_id зависимостей, которых не было в старой сборке
    explain: dict = field(default_factory=dict)  # project_id не перенесённого мода -> [причины простыми словами]


def _availability(project: str, loader: str, get_versions) -> str:
    """Под какие версии игры у мода всё-таки есть версии для этого загрузчика."""
    try:
        found = {gv for v in get_versions(project, None, loader) for gv in v.get("game_versions", ())}
    except modrinth.ModrinthError:
        return ""  # подсказка необязательна: без сети остаётся основная причина
    if not found:
        return f"Для {loader} версий нет вовсе: возможно, мод вышел только для другого загрузчика."
    ordered = sorted(found, key=version_key, reverse=True)
    return f"Версии для {loader} есть только под: {', '.join(ordered[:5])}" + (" и другие." if len(ordered) > 5 else ".")


def explain_blocked(root_id: str, plan, game_version: str, loader: str, get_versions, get_project) -> list[str]:
    """Почему мод не перенёсся, простыми словами; для отсутствующих модов добавляет, под какие версии игры они есть."""
    lines: list[str] = []
    for pid in dict.fromkeys(plan.missing):
        if pid == root_id:
            lines.append(f"У мода нет версии под {game_version} ({loader}).")
        else:
            lines.append(f"Ему нужен мод «{name_of(pid, get_project)}», но у того нет версии под {game_version} ({loader}).")
        lines.append(_availability(pid, loader, get_versions))
    for pid, other in dict.fromkeys(plan.conflicts):
        if pid == root_id:
            lines.append(f"Он несовместим с модом «{name_of(other, get_project)}».")
        else:
            lines.append(f"Его зависимость «{name_of(pid, get_project)}» несовместима с модом «{name_of(other, get_project)}».")
    return [line for line in lines if line] or list(plan.problems)


def migrate(
    pack: Pack,
    game_version: str,
    get_versions=modrinth.get_versions,
    get_project=modrinth.get_project,
) -> Migration:
    """Заново разбирает выбранные человеком моды под новую версию.

    Зависимости заново считаются из выбранных модов: ненужные отпадают, новые подтягиваются.
    """
    new = Pack(f"{pack.name} ({game_version})", game_version, pack.loader)
    result = Migration(new)
    old_ids = {m.project_id for m in pack.mods}
    for mod in (m for m in pack.mods if m.explicit):
        already = next((m for m in new.mods if m.project_id == mod.project_id), None)
        if already:  # мод уже подтянулся как зависимость раньше: теперь он ещё и выбран человеком
            already.explicit = True
            result.moved.append((mod.project_id, mod.version_number, already.version_number))
            continue
        plan = plan_install(
            mod.project_id, game_version, pack.loader, {m.project_id for m in new.mods}, get_versions, get_project
        )
        if plan.problems:
            result.blocked.append((mod.project_id, plan.problems))
            result.explain[mod.project_id] = explain_blocked(
                mod.project_id, plan, game_version, pack.loader, get_versions, get_project
            )
            continue
        new.apply(plan)
        for pid, version in plan.add.items():
            if pid == plan.root:
                result.moved.append((pid, mod.version_number, version["version_number"]))
            elif pid not in old_ids:
                result.new_deps.append(pid)
    titles = {m.project_id: m.title for m in pack.mods}  # названия берём из старой сборки, без запросов
    for mod in new.mods:
        mod.title = titles.get(mod.project_id, "")
    return result
