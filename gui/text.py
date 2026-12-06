"""Мелкие текстовые помощники для окна и локализация RU/EN (без Qt, поэтому проверяются тестами)."""
from html import escape
from urllib.parse import quote

from core.pack import safe_pack_filename as safe_filename  # noqa: F401  одно определение на весь проект

_LANG = "ru"


def get_lang() -> str:
    return _LANG


def set_lang(lang: str) -> None:
    global _LANG
    _LANG = "en" if lang == "en" else "ru"


def tr(ru: str, en: str) -> str:
    return en if _LANG == "en" else ru


def mods_word(n: int) -> str:
    """1 мод, 2 мода, 5 модов / 1 mod, 2 mods."""
    if _LANG == "en":
        return f"{n} mod" if n == 1 else f"{n} mods"
    if n % 10 == 1 and n % 100 != 11:
        word = "мод"
    elif 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        word = "мода"
    else:
        word = "модов"
    return f"{n} {word}"


def short_count(n: int) -> str:
    """260001414 -> «260 млн» / «260M», 782291 -> «782 тыс.» / «782K»."""
    if _LANG == "en":
        if n >= 1_000_000:
            return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + "M"
        if n >= 1_000:
            return f"{n // 1_000}K"
        return str(n)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}".rstrip("0").rstrip(".") + " млн"
    if n >= 1_000:
        return f"{n // 1_000} тыс."
    return str(n)


def shorten(text: str, limit: int = 90) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def side_label(client_side: str | None, server_side: str | None) -> str:
    """Преобразует поля client_side / server_side Modrinth в понятную подпись."""
    client = client_side in ("required", "optional")
    server = server_side in ("required", "optional")
    if client and server:
        return tr("Клиент и сервер", "Client & Server")
    if client:
        return tr("Клиент", "Client")
    if server:
        return tr("Сервер", "Server")
    return ""


def blocked_report_html(target: str, items: list[tuple[str, list[str], str]]) -> str:
    """HTML для окна «Подробнее»: у каждого не перенесённого мода причины и ссылка на его страницу.

    items: (название, [причины], project_id). Всё, что пришло от Modrinth, экранируется: названия задают авторы модов.
    """
    parts = [
        tr(
            f"<p>Эти моды не попадут в новую сборку: на {escape(target)} их пока нет или им не хватает зависимости.</p>",
            f"<p>These mods won't be included in the new build: they are not available for {escape(target)} yet or lack a dependency.</p>",
        )
    ]
    for title, reasons, project_id in items:
        parts.append(f"<h3>{escape(title)}</h3><ul>" + "".join(f"<li>{escape(r)}</li>" for r in reasons) + "</ul>")
        parts.append(
            f'<p><a href="https://modrinth.com/project/{quote(project_id, safe="")}">'
            + tr("Страница мода на Modrinth", "Mod page on Modrinth")
            + "</a></p>"
        )
    parts.append(
        tr(
            "<h4>Что можно сделать</h4><ul>"
            "<li>Подождать, пока автор выпустит версию под нужную игру.</li>"
            "<li>Найти замену: поиск в сборке показывает только моды, которые уже вышли на её версии.</li>"
            "<li>Выбрать другую версию игры, на которой вышли все нужные моды.</li></ul>",
            "<h4>What you can do</h4><ul>"
            "<li>Wait for the author to release a version for this game version.</li>"
            "<li>Find an alternative: search inside a build only shows mods available for its version.</li>"
            "<li>Choose another game version supported by all required mods.</li></ul>",
        )
    )
    return "".join(parts)
