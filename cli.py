"""Консольная обёртка для ручной проверки ядра."""
import sys

from pathlib import Path

from core.folder import apply_sync, import_folder, plan_sync
from core.installer import InstallError, install
from core.migrate import migrate
from core.modrinth import ModrinthError, get_versions, search_mods
from core.pack import Pack
from core.resolver import name_of, plan_install

USAGE = """\
python cli.py find <запрос> <версия игры> <загрузчик>
python cli.py versions <slug мода> <версия игры> <загрузчик>
python cli.py new <файл.json> <название> <версия игры> <загрузчик>
python cli.py add <файл.json> <slug мода>
python cli.py show <файл.json>
python cli.py install <файл.json> <папка mods>
python cli.py migrate <старая.json> <новая версия игры> <новая.json>
python cli.py import <папка mods> <версия игры> <загрузчик> <новая.json>
python cli.py sync <файл.json> <папка mods>
пример: python cli.py new my.json Моя 1.21.1 fabric"""


def cmd_import(mods_dir, game_version, loader, out):
    if Path(out).exists():
        print(f"Файл {out} уже существует, выбери другое имя.")
        return
    res = import_folder(mods_dir, Path(out).stem, game_version, loader)
    chosen = sum(m.explicit for m in res.pack.mods)
    print(f"Опознано: {len(res.pack.mods)} (из них выбранных: {chosen}), нет на Modrinth: {len(res.unknown)}")
    for filename in res.unknown:
        print("  ?", filename)
    for filename in res.mismatch:
        print("  ! возможно не под эти игру/загрузчик:", filename)
    if res.pack.mods:
        res.pack.save(out)
        print(f"Сборка сохранена в {out}. Файлы в папке не менялись.")


def cmd_sync(pack_path, mods_dir):
    pack = Pack.load(pack_path)
    plan = plan_sync(pack, mods_dir)
    sections = [
        ("Скачать", [m.filename for m in plan.install]),
        ("В корзину (другие версии модов из сборки)", plan.trash),
        ("Конфликт: имя занято чужим файлом", plan.conflicts),
        ("Не трогаю (не из сборки или не опознаны)", plan.foreign),
    ]
    for title, items in sections:
        if items:
            print(f"{title}: {len(items)}", *items, sep="\n   ")
    print(f"Уже на месте: {len(plan.keep)}")
    if not (plan.install or plan.trash or plan.conflicts):
        print("Папка уже соответствует сборке.")
        return
    if input("Продолжить? [y/N] ").strip().lower() != "y":
        print("Отменено, ничего не изменено.")
        return
    report = apply_sync(plan, pack, mods_dir)
    print(f"Скачано: {len(report.installed)}, убрано в корзину: {len(report.trashed)}, проблем: {len(report.problems)}")
    for problem in report.problems:
        print("  !", problem)


def main(argv: list[str]) -> None:
    cmd, args = (argv[0], argv[1:]) if argv else ("", [])
    try:
        if cmd == "find" and len(args) == 3:
            for hit in search_mods(*args):
                print(f"{hit['slug']:<30} {hit['title']} ({hit['downloads']} загрузок)")
        elif cmd == "versions" and len(args) == 3:
            versions = get_versions(*args)
            if not versions:
                print("Под эти версию и загрузчик мод не вышел.")
            for v in versions[:5]:
                deps = [d["dependency_type"] for d in v["dependencies"]]
                print(v["version_number"], v["version_type"], v["game_versions"], "зависимости:", deps or "нет")
        elif cmd == "new" and len(args) == 4:
            Pack(args[1], args[2], args[3]).save(args[0])
            print(f"Создана сборка {args[1]} ({args[2]}, {args[3]}) в {args[0]}")
        elif cmd == "add" and len(args) == 2:
            pack = Pack.load(args[0])
            plan = plan_install(args[1], pack.game_version, pack.loader, {m.project_id for m in pack.mods})
            if plan.problems:
                print("Не добавлено:", *plan.problems, sep="\n  ")
                return
            pack.apply(plan)
            pack.save(args[0])
            for v in plan.add.values():
                print(f"+ {name_of(v['project_id'])} {v['version_number']} ({v['version_type']})")
            if plan.optional:
                print("Можно добавить по желанию:", ", ".join(name_of(p) for p in plan.optional))
        elif cmd == "show" and len(args) == 1:
            pack = Pack.load(args[0])
            print(f"{pack.name}: {pack.game_version}, {pack.loader}, модов: {len(pack.mods)}")
            for m in pack.mods:
                print(f"  {'*' if m.explicit else ' '} {m.filename}")
            print("(* выбрано тобой, без звёздочки: зависимость)")
        elif cmd == "install" and len(args) == 2:
            report = install(Pack.load(args[0]), args[1])
            print(f"Скачано: {len(report.installed)}, уже было: {len(report.skipped)}, проблем: {len(report.problems)}")
            for problem in report.problems:
                print("  !", problem)
        elif cmd == "migrate" and len(args) == 3:
            old_path, target, new_path = args
            if Path(new_path).exists():
                print(f"Файл {new_path} уже существует, выбери другое имя.")
                return
            old = Pack.load(old_path)
            result = migrate(old, target)
            print(f"Перенос «{old.name}»: {old.game_version} -> {target}")
            for pid, old_v, new_v in result.moved:
                print(f"  ok  {name_of(pid)}: {old_v}" + (" (подходит и сюда)" if old_v == new_v else f" -> {new_v}"))
            for pid, problems in result.blocked:
                print(f"  НЕТ {name_of(pid)}:", *problems, sep="\n        ")
            if result.new_deps:
                print("  + новые зависимости:", ", ".join(name_of(p) for p in result.new_deps))
            chosen = sum(m.explicit for m in old.mods)
            print(f"Перенесено {len(result.moved)} из {chosen} выбранных модов.")
            if result.pack.mods:
                result.pack.save(new_path)
                print(f"Новая сборка сохранена в {new_path}; старая не тронута.")
            else:
                print("Переносить нечего, новый файл не создан.")
        elif cmd == "import" and len(args) == 4:
            cmd_import(*args)
        elif cmd == "sync" and len(args) == 2:
            cmd_sync(*args)
        else:
            print(USAGE)
    except (ModrinthError, InstallError) as e:
        print(e)


if __name__ == "__main__":
    main(sys.argv[1:])
