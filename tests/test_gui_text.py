from gui.text import get_lang, mods_word, safe_filename, set_lang, short_count, shorten, side_label, tr


def test_mods_word_russian_plural():
    assert [mods_word(n) for n in (0, 1, 2, 4, 5, 11, 12, 14, 21, 22, 25, 111)] == [
        "0 модов", "1 мод", "2 мода", "4 мода", "5 модов", "11 модов", "12 модов", "14 модов",
        "21 мод", "22 мода", "25 модов", "111 модов",
    ]


def test_short_count():
    assert short_count(260001414) == "260 млн" and short_count(1148747) == "1.1 млн"
    assert short_count(782291) == "782 тыс." and short_count(999) == "999"


def test_shorten_and_safe_filename():
    assert shorten("a  b\nc") == "a b c" and len(shorten("x" * 200)) == 90 and shorten("x" * 200).endswith("…")
    assert safe_filename('Моя: сборка/1?') == "Моя_ сборка_1_" and safe_filename("  ..  ") == "сборка"


def test_side_label():
    assert side_label("required", "unsupported") == "Клиент"
    assert side_label("unsupported", "required") == "Сервер"
    assert side_label("required", "optional") == "Клиент и сервер"
    assert side_label("unsupported", "unsupported") == ""
    assert side_label(None, None) == ""


def test_language_switching():
    prev = get_lang()
    try:
        set_lang("en")
        assert get_lang() == "en"
        assert tr("Привет", "Hello") == "Hello"
        assert mods_word(1) == "1 mod" and mods_word(3) == "3 mods"
        assert short_count(2_500_000) == "2.5M" and short_count(42_000) == "42K"
        assert side_label("required", "unsupported") == "Client"
        assert side_label("unsupported", "required") == "Server"
        assert side_label("required", "optional") == "Client & Server"
    finally:
        set_lang(prev)


def test_blocked_report_html_escapes_markup_from_modrinth_and_builds_links():
    from gui.text import blocked_report_html

    html = blocked_report_html("1.21.11", [("<b>Evil</b> & Co", ["Нужен мод «X»", "<script>alert(1)</script>"], "ab/cd")])
    assert "<b>Evil</b>" not in html and "&lt;b&gt;Evil&lt;/b&gt; &amp; Co" in html
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert 'href="https://modrinth.com/project/ab%2Fcd"' in html  # id не может вырваться из адреса
    assert "на 1.21.11" in html and "Что можно сделать" in html
