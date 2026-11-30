import csv

import hook_words as hw

FIELDS = ["id", "title", "type", "date", "views", "likes", "cover_text", "transcript", "caption"]


def write(tmp_path, rows):
    p = tmp_path / "export.csv"
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for i, r in enumerate(rows):
            w.writerow({"id": str(i), "title": "", "type": "reel", "date": "2026-11-01",
                        "views": "0", "likes": "0", "cover_text": "", "transcript": "", "caption": "", **r})
    return p


def reels(tmp_path):
    rows = [
        {"transcript": "Китай выпустил бесплатную модель", "views": "10000"},
        {"transcript": "Claude Code теперь бесплатно", "views": "8000"},
        {"transcript": "Хватит строить AI автоматизации с нуля", "views": "400"},
        {"transcript": "Обычный ролик без слова", "views": "1000"},
        {"transcript": "Ещё один обычный ролик", "views": "2000"},
        {"transcript": "x" * 250 + " бесплатно в самом конце", "views": "50000"},
        {"cover_text": "АВТОМАТИЗАЦИЯ ЗА ВЕЧЕР", "views": "600"},
        {"type": "carousel", "transcript": "бесплатно", "views": "0", "likes": "900"},
    ]
    return write(tmp_path, rows)


def test_head_only_ignores_word_late_in_transcript(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    res = hw.check(rows, "бесплатн")
    assert res["n"] == 2  # «в самом конце» дальше 200 знаков — не хук
    assert res["median"] == 9000


def test_full_transcript_finds_late_word(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    assert hw.check(rows, "бесплатн", full=True)["n"] == 3


def test_cover_text_and_case_count(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    res = hw.check(rows, "Автоматизац")
    assert res["n"] == 2
    assert res["median"] == 500


def test_ratio_against_account_median_of_same_type(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    assert len(rows) == 7  # карусель не смешивается с рилсами
    res = hw.check(rows, "бесплатн")
    assert res["account"] == 2000
    assert res["ratio"] == 4.5


def test_carousel_measured_by_likes(tmp_path):
    rows = hw.load(reels(tmp_path), "carousel")
    res = hw.check(rows, "бесплатн", kind="carousel")
    assert res["n"] == 1 and res["median"] == 900


def test_yo_equals_e(tmp_path):
    p = write(tmp_path, [{"transcript": "Всё ещё платишь", "views": "100"}])
    rows = hw.load(p, "reel")
    assert hw.check(rows, "все еще")["n"] == 1


def test_stem_matches_word_start_only(tmp_path):
    p = write(tmp_path, [{"transcript": "Один разработчик выложил", "views": "100"},
                         {"transcript": "работа мечты", "views": "100"},
                         {"transcript": "Собери бота за вечер", "views": "100"},
                         {"transcript": "(бот) в скобках", "views": "100"}])
    rows = hw.load(p, "reel")
    assert hw.check(rows, "бот")["n"] == 2


def test_star_matches_inside_word(tmp_path):
    p = write(tmp_path, [{"transcript": "Хочешь завайбкодить лендинг", "views": "100"},
                         {"transcript": "вайб-кодинг", "views": "100"}])
    rows = hw.load(p, "reel")
    assert hw.check(rows, "вайб")["n"] == 1
    assert hw.check(rows, "*вайб")["n"] == 2


def test_line_no_data(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    assert hw.line(hw.check(rows, "вайб")) == "по выгрузке: «вайб» — данных нет (0 из 7 рилсов)"


def test_line_flags_small_group(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    out = hw.line(hw.check(rows, "бесплатн"))
    assert out.startswith("по выгрузке: «бесплатн» — 2 рилса, медиана 9 000 (×4,5 к аккаунту 2 000)")
    assert "мало, n < 5" in out


def test_line_single_hit_has_no_median_word(tmp_path):
    rows = hw.load(reels(tmp_path), "reel")
    out = hw.line(hw.check(rows, "китай"))
    assert out.startswith("по выгрузке: «китай» — 1 рилс, 10 000 (×5,0")


def test_line_big_group_not_flagged(tmp_path):
    p = write(tmp_path, [{"transcript": "бот для бизнеса", "views": str(v)} for v in (100, 200, 300, 400, 500)]
              + [{"transcript": "другое", "views": "1000"}])
    out = hw.line(hw.check(hw.load(p, "reel"), "бот"))
    assert "мало" not in out
    assert "5 рилсов, медиана 300" in out


def test_plural():
    f = ("рилс", "рилса", "рилсов")
    assert [hw.plural(n, f) for n in (1, 2, 5, 11, 12, 21, 22, 25, 111)] == \
        ["рилс", "рилса", "рилсов", "рилсов", "рилсов", "рилс", "рилса", "рилсов", "рилсов"]


def test_cli_prints_header_and_lines(tmp_path, capsys):
    code = hw.main([str(reels(tmp_path)), "бесплатн", "вайб"])
    out = capsys.readouterr().out
    assert code == 0
    assert out.startswith("Аккаунт: 7 рилсов, 2026-11-01 → 2026-11-01, медиана 2 000.")
    assert "по выгрузке: «бесплатн»" in out and "по выгрузке: «вайб» — данных нет" in out


def test_cli_missing_file(tmp_path, capsys):
    assert hw.main([str(tmp_path / "nope.csv"), "бот"]) == 2
