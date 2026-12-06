from core.modrinth import API, build_url


def test_none_params_are_skipped():
    assert build_url("/x", a=None, b=1) == f"{API}/x?b=1"


def test_list_params_are_json_encoded():
    assert build_url("/p/version", loaders=["fabric"]) == f"{API}/p/version?loaders=%5B%22fabric%22%5D"


def test_search_facets_in_url():
    url = build_url("/search", query="sodium", facets=[["versions:1.21.1"], ["categories:fabric"]])
    assert url.startswith(f"{API}/search?query=sodium&facets=")
    assert "versions%3A1.21.1" in url and "categories%3Afabric" in url


def test_game_versions_only_releases_newest_first():
    from core import modrinth

    real = modrinth._request
    modrinth._request = lambda url: [
        {"version": "1.20.4", "version_type": "release", "date": "2023-12-07"},
        {"version": "24w14a", "version_type": "snapshot", "date": "2024-04-03"},
        {"version": "1.21", "version_type": "release", "date": "2024-06-13"},
    ]
    try:
        assert modrinth.game_versions() == ["1.21", "1.20.4"]
    finally:
        modrinth._request = real
