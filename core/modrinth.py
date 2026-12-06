"""Клиент Modrinth API v2: поиск модов и получение версий."""
import json
import urllib.error
import urllib.parse
import urllib.request

from core.config import USER_AGENT

API = "https://api.modrinth.com/v2"


class ModrinthError(Exception):
    """Любая проблема при общении с Modrinth (сеть, 404, 429 и т.д.)."""


def build_url(path: str, **params) -> str:
    """Собирает URL. Списки и словари кодируются в JSON, как требует API; None пропускается."""
    query = {
        k: json.dumps(v) if isinstance(v, (list, dict)) else v
        for k, v in params.items()
        if v is not None
    }
    return f"{API}{path}?{urllib.parse.urlencode(query)}"


def _request(url: str, body: dict | None = None):
    """GET, а если передан body, то POST с JSON."""
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": USER_AGENT, **({"Content-Type": "application/json"} if data else {})}
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        # shortcut: 429 (лимит запросов) не повторяем, просто сообщаем; добавить повтор, когда начнём слать пачки запросов
        raise ModrinthError(f"Modrinth ответил {e.code}: {url}") from e
    except OSError as e:  # нет сети, таймаут и т.п.
        raise ModrinthError(f"Нет связи с Modrinth: {e}") from e


def search_mods(query: str, game_version: str, loader: str, limit: int = 20) -> list[dict]:
    """Ищет моды, у которых есть версия под нужную игру и загрузчик."""
    facets = [
        ["project_type:mod"],
        [f"versions:{game_version}"],
        [f"categories:{loader}"],
    ]
    return _request(build_url("/search", query=query, facets=facets, limit=limit))["hits"]


def get_versions(project: str, game_version: str | None = None, loader: str | None = None) -> list[dict]:
    """Версии мода (project: id или slug), новые первыми.

    Пустой список значит: под эти игру и загрузчик мод не вышел.
    """
    return _request(
        build_url(
            f"/project/{urllib.parse.quote(project)}/version",
            game_versions=[game_version] if game_version else None,
            loaders=[loader] if loader else None,
        )
    )


def get_project(project: str) -> dict:
    """Данные мода (title, slug и т.д.) по id или slug."""
    return _request(f"{API}/project/{urllib.parse.quote(project)}")


MAX_IMAGE_BYTES = 6 * 1024 * 1024  # больше не берём: оригиналы скриншотов бывают по десятку мегабайт


def fetch_image(url: str | None, timeout: int = 8) -> bytes | None:
    """Скачивает картинку по URL; при ошибке или слишком большом файле возвращает None, чтобы не срывать показ карточки мода."""
    if not url:
        return None
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read(MAX_IMAGE_BYTES + 1)
    except OSError:  # HTTPError и таймауты тоже OSError
        return None
    return data if len(data) <= MAX_IMAGE_BYTES else None


def get_project_details(project: str, max_gallery: int = 4) -> dict:
    """Полная карточка мода: данные проекта, иконка и до max_gallery скриншотов."""
    data = get_project(project)
    icon = fetch_image(data.get("icon_url"))
    gallery_items = sorted(data.get("gallery") or [], key=lambda g: g.get("ordering", 0))[:max_gallery]
    gallery: list[tuple[dict, bytes]] = []
    for item in gallery_items:
        img = fetch_image(item.get("url") or item.get("raw_url"))
        if img:
            gallery.append((item, img))
    return {"project": data, "icon": icon, "gallery": gallery}


def versions_by_hashes(hashes: list[str]) -> dict:
    """Опознаёт файлы по sha512: {хеш: версия мода}. Хеши, которых нет на Modrinth, в ответе отсутствуют."""
    if not hashes:
        return {}
    return _request(f"{API}/version_files", {"hashes": hashes, "algorithm": "sha512"})


def get_versions_by_ids(version_ids: list[str]) -> list[dict]:
    """Данные сразу по списку version_id одним запросом."""
    if not version_ids:
        return []
    return _request(build_url("/versions", ids=version_ids))


def game_versions() -> list[str]:
    """Релизные версии игры, новые первыми (снапшоты не берём)."""
    tags = _request(f"{API}/tag/game_version")
    releases = [t for t in tags if t["version_type"] == "release"]
    return [t["version"] for t in sorted(releases, key=lambda t: t.get("date", ""), reverse=True)]
