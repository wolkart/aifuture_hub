import json

import samples


CHIPS = {"id": "card-chips", "source": "card", "template": "chips", "duration": 3.5,
         "slots": {"title": "Что внутри", "groups": [{"label": "Источники", "chips": [{"text": "RSS"}, {"text": "Каналы"}]}]}}
WIDE = {"id": "wide-number", "source": "scene", "template": "wide_number", "slots": {"value": "×10"}}


def fake_render(calls):
    def render(project_dir, mp4, preview_t, preview):
        calls.append(mp4.name)
        mp4.write_bytes(b"mp4")
        preview.write_bytes(b"png")
    return render


def test_card_project_built(tmp_path, theme, fake_gsap):
    meta = samples.build_card_project(CHIPS, theme, tmp_path / "p")
    html = (tmp_path / "p" / "index.html").read_text(encoding="utf-8")
    assert 'data-duration="3.500"' in html and "Что внутри" in html
    assert f"linear-gradient(180deg, {theme['bg_dark'][0]}" in html
    assert meta["duration"] == 3.5 and meta["size"] == [1080, 1920] and meta["layout"] == "full"


def test_scene_project_built_without_index(tmp_path, theme, fake_gsap):
    meta = samples.build_scene_project(WIDE, theme, tmp_path / "p", tmp_path)
    assert (tmp_path / "p" / "index.html").exists()
    assert meta["size"] == [1920, 1080] and meta["layout"] == "overlay" and meta["events"]
    assert not (tmp_path / "index.json").exists()


def test_skip_when_hash_same(tmp_path, theme, fake_gsap):
    calls = []
    lib = tmp_path
    assert samples.render_sample(CHIPS, theme, lib, renderer=fake_render(calls)) == "rendered"
    meta = json.loads((lib / "_образцы" / "card-chips" / "meta.json").read_text(encoding="utf-8"))
    assert meta["hash"] == samples.sample_hash(CHIPS)
    assert samples.render_sample(CHIPS, theme, lib, renderer=fake_render(calls)) == "skipped"
    changed = dict(CHIPS, slots=dict(CHIPS["slots"], title="Другое"))
    assert samples.render_sample(changed, theme, lib, renderer=fake_render(calls)) == "rendered"
    assert samples.render_sample(changed, theme, lib, renderer=fake_render(calls), force=True) == "rendered"
    assert calls == ["card-chips.mp4"] * 3


def test_modules_register_templates(tmp_path, theme, fake_gsap):
    mod = tmp_path / "mods" / "my_cards.py"
    mod.parent.mkdir()
    mod.write_text(
        "import cards\n"
        "def t_zzz(cid, a, b, s, c):\n"
        "    c.card_in_out(cid, a, b)\n"
        "    return '<div class=\"card\">' + cards.esc(s.get('text', '')) + '</div>'\n"
        "cards.TEMPLATES['zzz'] = t_zzz\n", encoding="utf-8")
    samples.load_modules([str(mod)])
    samples.build_card_project({"id": "card-zzz", "template": "zzz", "slots": {"text": "свой шаблон"}},
                               theme, tmp_path / "p")
    assert "свой шаблон" in (tmp_path / "p" / "index.html").read_text(encoding="utf-8")


def test_broken_sample_reported_not_fatal(tmp_path, theme, fake_gsap):
    bad = {"id": "card-nope", "source": "card", "template": "нет-такого"}
    res = samples.render_all([bad, CHIPS], theme, tmp_path, renderer=fake_render([]))
    assert res["rendered"] == ["card-chips"] and res["errors"][0][0] == "card-nope"


def test_card_preview_after_last_anchor(tmp_path, theme, fake_gsap):
    s = {"id": "card-chips", "template": "chips", "duration": 3.5,
         "slots": {"title": "x", "groups": [{"label": "g", "label_at": 0.4,
                                             "chips": [{"text": "a", "at": 1.2}, {"text": "b", "at": 2.0}]}]}}
    assert samples.build_card_project(s, theme, tmp_path / "a")["preview_t"] == 2.35
    late = dict(s, slots={"title": "x", "groups": [{"label": "g", "chips": [{"text": "a", "at": 3.4}]}]})
    assert samples.build_card_project(late, theme, tmp_path / "b")["preview_t"] == 3.1    # не позже ухода
    bare = dict(s, slots={"title": "x"})
    assert samples.build_card_project(bare, theme, tmp_path / "c")["preview_t"] == 2.1    # 0,6 длины
