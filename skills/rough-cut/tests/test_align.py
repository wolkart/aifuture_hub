import math
import random

import numpy as np
import pytest

import align as al


def test_letters_digits_as_russian_words_and_no_soft_sign():
    assert "".join(al.letters("спрашивать")) == "sprashivat"          # «ь» не звучит — не буква модели
    assert "".join(al.letters("180.")) == "stovosemdesiat"
    assert "".join(al.letters("N8N,")) == "nvosemn"
    assert al.letters("—") == []


def test_to_cyr_reads_back():
    assert al.to_cyr("nazhat") == "нажат"
    assert al.to_cyr("shto") == "што"


def test_frame_targets_repeat_needs_blank():
    # «s s» одной буквой подряд — одна цель; через пустой кадр — новая
    assert al.frame_targets([0, 5, 5, 0, 5, 7, 7, 0]) == [-1, 0, 0, -1, 1, 2, 2, -1]


def test_cores_from_path_skips_star():
    star = 31
    owner = [None, 0, 0, None, 1, None]           # <star> a b <star> c <star>
    path = [star, star, 4, 0, 5, star, star, 6, 0, star]
    assert al.cores_from_path(path, owner) == {0: (2, 4), 1: (7, 7)}


def test_silences_and_chunk_bounds():
    voiced = [True] * 100 + [False] * 40 + [True] * 100
    assert al.silences(voiced) == [pytest.approx((1.0, 1.4))]
    sil = [(29.0, 29.6), (31.0, 31.5), (75.0, 76.0)]
    assert al.chunk_bounds(120.0, sil) == [(0.0, 31.25), (31.25, 75.5), (75.5, 120.0)]
    assert al.chunk_bounds(150.0, []) == [(0.0, 60.0), (60.0, 120.0), (120.0, 150.0)]


def test_whisper_mid_ignores_stretched_tail():
    assert al.whisper_mid({"start": 10.0, "end": 17.0}) == 10.5
    assert al.whisper_mid({"start": 10.0, "end": 10.4}) == 10.2


def test_heard_in_collapses_repeats():
    inv = {4: "a", 6: "e", 13: "m"}
    am = np.array([0, 6, 6, 0, 6, 13, 0, 0])
    assert al.heard_in(am, 0, 8, inv=inv) == ("eem", 1, 5)


SR = al.SR


def tone(sec, f=150):
    return np.array([0.3 * math.sin(2 * math.pi * f * i / SR) for i in range(int(sec * SR))], np.float32)


def noise(sec, amp=0.3):
    rnd = random.Random(1)
    return np.array([amp * (rnd.random() * 2 - 1) for _ in range(int(sec * SR))], np.float32)


def test_pitched_share_voice_vs_breath():
    x = np.concatenate([tone(0.5), noise(0.5)])
    assert al.pitched_share(x, 0.0, 0.5) > 0.9          # звонкое «э-э»
    assert al.pitched_share(x, 0.5, 1.0) < 0.1          # вдох, шорох
    assert al.pitched_share(np.zeros(SR, np.float32), 0, 1) == 0.0


def test_marks_heard_and_sound():
    fs = 0.02
    words = [{"word": "можно"}, {"word": "нажать"}, {"word": "код,"}, {"word": "уже"}]
    cores = {0: (0, 10), 1: (40, 50), 2: (60, 70), 3: (130, 140)}
    am = np.zeros(150, int)
    am[20:30:3] = [13, 4, 6, 6]                           # между 0 и 1 слышно «m a e e»
    x = np.concatenate([np.zeros(int(1.5 * SR), np.float32), tone(1.0), np.zeros(int(0.5 * SR), np.float32)])
    n = len(x) // int(SR * al.HOP)
    rms = np.sqrt((x[: n * int(SR * al.HOP)].reshape(n, -1) ** 2).mean(1) + 1e-12)
    voiced = 20 * np.log10(rms) > al.SPEECH_DB
    out = al.marks(words, cores, am, voiced, fs, {13: "m", 4: "a", 6: "e"}, x=x)
    assert [(m["junk"], m["kind"], m["after"]) for m in out] == [(1, "heard", 0), (2, "sound", 2)]
    assert out[0]["word"].startswith("[?1 «маее»")   # «е», пусто, «е» — два звука and out[0]["start"] >= 11 * fs + al.TAIL - 0.02 - 1e-9
    assert out[1]["word"].startswith("[?2 звук") and 1.5 <= out[1]["start"] < out[1]["end"] <= 2.5


def test_marks_skip_breath_and_unaligned_neighbour():
    fs = 0.02
    words = [{"word": "a"}, {"word": "b"}, {"word": "c"}]
    x = np.concatenate([np.zeros(int(1.5 * SR), np.float32), noise(1.0), np.zeros(int(0.5 * SR), np.float32)])
    n = len(x) // int(SR * al.HOP)
    rms = np.sqrt((x[: n * int(SR * al.HOP)].reshape(n, -1) ** 2).mean(1) + 1e-12)
    voiced = 20 * np.log10(rms) > al.SPEECH_DB
    am = np.zeros(150, int)
    assert al.marks(words, {0: (60, 70), 1: (130, 140)}, am, voiced, fs, {}, x=x) == []   # шум без тона
    assert al.marks(words, {0: (60, 70), 2: (130, 140)}, am, voiced, fs, {}, x=x) == []   # «b» не выровнено


def test_default_out_name():
    assert al.default_out("export/a.wav.words.json").name == "a.wav.aligned.words.json"


def test_fix_edges_moves_first_letter_off_filler():
    # «эти»: «э» встало на запинку (кадр 10), а модель слышит «э» вплотную к «т» (кадр 38)
    am = np.zeros(60, int)
    am[10], am[38] = 6, 6
    sp = [(10, 10), (40, 41), (44, 45)]
    assert al.fix_edges(sp, [6, 10, 5], am, max_gap=12, back=8) == [(38, 38), (40, 41), (44, 45)]
    am[38] = 0                                     # не слышно рядом — ставим за back кадров
    assert al.fix_edges(sp, [6, 10, 5], am, max_gap=12, back=8)[0] == (32, 32)


def test_fix_edges_moves_last_letter_and_keeps_tight_words():
    am = np.zeros(60, int)
    am[23] = 5
    sp = [(10, 11), (14, 15), (50, 50)]            # последняя буква утащена на 35 кадров вперёд
    assert al.fix_edges(sp, [4, 10, 5], am, max_gap=12, back=8)[-1] == (23, 23)
    tight = [(10, 11), (14, 15), (18, 19)]
    assert al.fix_edges(tight, [4, 10, 5], am, 12, 8) == tight
    assert al.fix_edges([(5, 6)], [4], am, 12, 8) == [(5, 6)]   # слово из одной буквы не трогаем


def test_hum_and_letters_split_by_long_pause_are_two_marks():
    # «Вот. эээ … не все Не»: мычание и буквы разделены паузой 0,7 с — две метки, обе режутся
    fs = 0.02
    words = [{"word": "Вот."}, {"word": "Не"}]
    cores = {0: (0, 10), 1: (100, 110)}
    am = np.zeros(120, int)
    am[80:90:3] = [7, 6, 24, 11]                   # «n e v s» — тихо, без звука вокруг
    x = np.concatenate([np.zeros(int(0.4 * SR), np.float32), tone(0.5), np.zeros(int(1.6 * SR), np.float32)])
    n = len(x) // int(SR * al.HOP)
    rms = np.sqrt((x[: n * int(SR * al.HOP)].reshape(n, -1) ** 2).mean(1) + 1e-12)
    voiced = 20 * np.log10(rms) > al.SPEECH_DB
    m = al.marks(words, cores, am, voiced, fs, {7: "n", 6: "e", 24: "v", 11: "s"}, x=x)
    assert [(k["junk"], k["kind"]) for k in m] == [(1, "sound"), (2, "heard")]
    assert m[0]["start"] <= 0.41 and m[0]["end"] >= 0.89 and m[1]["start"] >= 1.5


def test_runs_merge_short_pauses_only():
    mask = [False] * 5 + [True] * 10 + [False] * 30 + [True] * 5 + [False] * 60 + [True] * 3
    assert al.runs(mask, 0, len(mask)) == [(5, 50, 15), (110, 113, 3)]   # 0,3 с склеены, 0,6 с — нет


def test_gap_db_follows_silence_floor():
    assert al.gap_db(np.array([-180.0] * 50 + [-25.0] * 50)) == -55.0    # шумодав: тихое «э» уже звук
    assert al.gap_db(np.array([-44.0] * 50 + [-25.0] * 50)) == al.SPEECH_DB   # шумная камера
