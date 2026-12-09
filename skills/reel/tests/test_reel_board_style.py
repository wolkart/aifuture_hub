"""Стиль «доска» (2026-12-09): маркер ударных слов, карточка крупных слов, б-ролл окном на точках."""
import build_main
import captions as cap
import inserts as ins
import settings as settings_mod
from conftest import make_words


def theme():
    return settings_mod.default()["theme"]


def opts(**over):
    o = dict(settings_mod.default()["captions"], style="word")
    o.update(over)
    return o


def test_settings_keys_parse(tmp_path):
    raw = {"субтитры": {"ударные_вид": "маркер", "заголовок_подложка": "стекло"},
           "монтаж": {"броллы": {"окно_на_точках": True}}}
    s = settings_mod.resolve(raw, tmp_path)
    assert s["captions"]["accent_look"] == "marker"
    assert s["captions"]["title_plate"] == "glass"
    assert s["edit"]["broll_window"] is True
    d = settings_mod.default()
    assert d["captions"]["accent_look"] == "color" and d["captions"]["title_plate"] is None
    assert d["edit"]["broll_window"] is False


def test_marker_wraps_accent_word_and_drops_spot():
    ws = make_words("рабочую силу")
    beats = cap.word_beats([ws], dur=5.0)
    css, body, _ = cap.render_words(beats, opts(accent_look="marker"), theme(), accent_words=["рабочую"])
    first = next(b for b in body if "р</span>" in b)
    assert 'class="mk"' in first and "nospot" in first
    assert ".mk" in css
    other = next(b for b in body if "с</span>" in b)
    assert 'class="mk"' not in other and "nospot" not in other


def test_color_look_unchanged():
    ws = make_words("рабочую силу")
    beats = cap.word_beats([ws], dur=5.0)
    _, body, _ = cap.render_words(beats, opts(), theme(), accent_words=["рабочую"])
    assert all('class="mk"' not in b for b in body)


def test_light_window_makes_dark_text_and_half_goes_under_window():
    ws = make_words("раз два три")
    beats = cap.word_beats([ws], dur=5.0)
    full = [(0.0, 5.0, "full")]
    _, body, _ = cap.render_words(beats, opts(), theme(), light_windows=full)
    assert all("onlight" in b for b in body)
    half = [(0.0, 5.0, "half")]
    o = opts()
    _, body, _ = cap.render_words(beats, o, theme(), half_windows=[(0.0, 5.0)], light_windows=half)
    assert all(f'top:{o["top_window_px"]}px' in b for b in body)


def test_title_split_keeps_preposition_with_last_word():
    up, low = cap.title_split(make_words("впервые в истории"))
    assert [w["text"] for w in up] == ["впервые"]
    assert [w["text"] for w in low] == ["в", "истории"]


def test_cap_first_skips_markup():
    assert cap.cap_first("впервые") == "Впервые"
    assert cap.cap_first("[[ахх]] да") == "[[Ахх]] да"


def test_title_plate_glass_has_blurred_copy_and_capital():
    pages = cap.title_pages([make_words("впервые в истории")], dur=5.0)
    o = opts(style="title", title_plate="glass", glass_src="base.mp4")
    css, body, js = cap.render_title(pages, o, theme())
    html = "".join(body)
    assert 'class="tp"' in html and 'class="gl"' in html and 'src="base.mp4"' in html
    assert "Впервые" in html and "в истории" in html
    assert "text-transform: uppercase" not in css.split(".tp")[1]
    card = cap.render_title(pages, opts(style="title", title_plate="card"), theme())[1]
    assert 'class="gl"' not in "".join(card)


def test_mark_windows_landscape_only_and_plan_override(tmp_path):
    f = tmp_path / "a.mp4"
    f.write_bytes(b"x")
    sizes = {"wide": (1920, 1080), "tall": (1080, 1920)}
    rows = [{"path": str(f), "a": 0, "b": 1, "layout": "half", "kind": "wide"},
            {"path": str(f), "a": 1, "b": 2, "layout": "full", "kind": "tall"},
            {"path": str(f), "a": 2, "b": 3, "layout": "full", "kind": "wide", "window": False}]
    ins.mark_windows(rows, True, lambda p, it=iter(["wide", "tall", "wide"]): sizes[next(it)])
    assert rows[0]["win"] == (1920, 1080) and rows[1]["win"] is None and rows[2]["win"] is None
    assert ins.window_spans(rows) == [(0, 1, "half")]


def test_window_box_fits_zones():
    left, top, w, h = ins.window_box(1920, 1080, "half")
    assert w == 960 and top >= ins.WIN_HALF_ZONE[0] and top + h <= ins.WIN_HALF_ZONE[1]
    left, top, w, h = ins.window_box(1080, 1080, "half")
    assert h == ins.WIN_MAX_H["half"] and left == (1080 - w) // 2


def test_render_html_window_panel_and_no_seam():
    r = {"a": 1.0, "b": 2.0, "rate": 1, "in": 0.0, "layout": "half", "pos": "50% 50%", "win": (1920, 1080),
         "tag": "01 · nano banana"}
    page = build_main.render_html(5.0, [], [r], [[1.0, 2.0]], "#000", ["b.mp4"], theme=theme(), fonts={})
    assert 'id="brw0"' in page and "radial-gradient" in page and "border-radius:28px" in page
    assert 'id="seam0"' not in page and "nano banana" in page
    old = build_main.render_html(5.0, [], [dict(r, win=None)], [[1.0, 2.0]], "#000", ["b.mp4"], theme=theme())
    assert 'id="brw0"' not in old and 'id="seam0"' in old
