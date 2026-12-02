#!/usr/bin/env python3
"""Точное время слов и «звук без слов» для локальной расшифровки, без облака.

Whisper пишет текст хорошо, но время слов врёт: растягивает соседнее слово на запинку,
дубль или обрыв, и мусор прячется. На записи с эталоном Scribe (2026-12-02) «на» длилось
0,56 с и накрывало второе «нажать». align.py заново ставит каждое слово на звук моделью
выравнивания MMS (Meta, многоязычная, ONNX, ~1,3 ГБ разово) и смотрит, что звучит между
словами:

  [?N «назват» 0.4с] — модель слышит буквы, которых нет в тексте: дубль, обрыв, «ээ»;
  [?N звук 0.6с]     — громко, а букв нет: мычание, «э-э» без букв, шум.

Метки встают в words.json как слова с полем "junk": N, их видно в `longform.py lines`.
Решает Claude: `"junk": [N, …]` в plan.json, и `longform.py build` режет. Сам скрипт
ничего не режет: рядом с английским словом или ошибкой Whisper метка бывает ложной.

Длинная запись выравнивается кусками по 30–60 с, границы кусков — настоящие паузы в звуке.

usage: align.py <звук> <words.json> [-o out.json] [--model PATH]
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SR = 16000
HOP = 0.01                 # шаг громкости, с
SPEECH_DB = -38.0          # громче — речь (порог тишины longform)
MIN_SIL = 0.3              # пауза, на которой можно резать файл на куски
CHUNK, MAX_CHUNK, MARGIN = 30.0, 60.0, 1.5
MIN_LETTERS = 2            # букв между словами — метка «слышу»
MIN_SOUND = 0.35           # громкого без букв, с — метка «звук»
TAIL, HEAD = 0.12, 0.07    # хвост слова после последней буквы / разгон до первой («д» в «даже»)
RUN_MERGE = 0.5            # паузы короче — один кусок звука между словами
MIN_MARK = 0.08            # метка короче — не метка
EDGE_GAP, EDGE_BACK = 0.25, 0.15   # оторванная крайняя буква слова (fix_edges), с
DEPS = ["ctc-forced-aligner==1.0.2", "unidecode", "num2words", "numpy"]
MODEL = Path.home() / ".cache" / "rough-cut" / "mms_fa.onnx"
MIN_PITCHED = 0.25         # доля звонких кадров в «звуке»: меньше — вдох, щелчок (у них 0–10 %); «ммм» бывает 33 %
# Без апострофа: «ь» не звучит, модель его почти не слышит и ставит куда придётся —
# «спрашивать'» растянулось на «опубли-- ээ» после себя (2026-12-02).
LATIN = set("abcdefghijklmnopqrstuvwxyz")
TO_CYR = [("shch", "щ"), ("zh", "ж"), ("kh", "х"), ("ts", "ц"), ("ch", "ч"), ("sh", "ш"),
          ("ya", "я"), ("yu", "ю"), ("yo", "ё")] + list(zip(
    "abvgdeziyklmnoprstufhcwqjx'", "абвгдезиыклмнопрстуфхквкйкь"))


def letters(word):
    """Слово → буквы модели: латиница, цифры — словами по-русски («180» → «сто восемьдесят»)."""
    from num2words import num2words
    from unidecode import unidecode
    w = re.sub(r"\d+", lambda m: " " + num2words(int(m.group()), lang="ru") + " ", word.lower())
    return [c for c in unidecode(w).lower() if c in LATIN]


def to_cyr(lat):
    """Грубо обратно в кириллицу — метку читать человеку («nazvat» → «назват»)."""
    out, i = "", 0
    while i < len(lat):
        for a, b in TO_CYR:
            if lat.startswith(a, i):
                out += b
                i += len(a)
                break
        else:
            out += lat[i]
            i += 1
    return out


def frame_targets(path, blank=0):
    """Путь выравнивания (метка на кадр) → номер цели на кадр, −1 — пусто.
    Новая цель — каждая непустая метка, отличная от метки прошлого кадра
    (повтор одной буквы в слове CTC всегда разделяет пустым кадром)."""
    out, pos, prev = [], -1, blank
    for lab in path:
        if lab != blank and lab != prev:
            pos += 1
        out.append(pos if lab != blank else -1)
        prev = lab
    return out


def letter_spans(path, owner, blank=0):
    """Кадры каждой буквы каждого слова: {номер слова: [(первый кадр, последний), …]} по порядку."""
    spans, by_target = {}, {}
    for f, ti in enumerate(frame_targets(path, blank)):
        if ti >= 0 and owner[ti] is not None:
            a, _ = by_target.get(ti, (f, f))
            by_target[ti] = (a, f)
    for ti in sorted(by_target):
        spans.setdefault(owner[ti], []).append(by_target[ti])
    return spans


def fix_edges(sp, ids, am, max_gap, back):
    """Крайняя буква, оторванная от остальных > max_gap кадров, — это не она, а похожий звук
    рядом: «э» запинки вместо «э» в «эти» (2026-12-02, «вносить э э эти»). Ставим её туда, где
    модель её слышит вплотную к слову, а не слышит — за back кадров до соседней буквы."""
    sp = list(sp)
    if len(sp) >= 2 and sp[1][0] - sp[0][1] > max_gap:
        near = [f for f in range(sp[0][1] + 1, sp[1][0]) if am[f] == ids[0]]
        f = near[-1] if near else max(sp[0][1] + 1, sp[1][0] - back)
        sp[0] = (f, f)
    if len(sp) >= 2 and sp[-1][0] - sp[-2][1] > max_gap:
        near = [f for f in range(sp[-2][1] + 1, sp[-1][0]) if am[f] == ids[-1]]
        f = near[0] if near else min(sp[-1][0] - 1, sp[-2][1] + back)
        sp[-1] = (f, f)
    return sp


def cores_from_path(path, owner, blank=0, am=None, ids=None, max_gap=12, back=8):
    """Кадры от первой до последней буквы каждого слова: {номер слова: (кадр, кадр)}.
    С am (что модель слышит) и ids (буквы слов) чинит оторванные крайние буквы — fix_edges."""
    cores = {}
    for w, sp in letter_spans(path, owner, blank).items():
        if am is not None and ids is not None:
            sp = fix_edges(sp, ids[w], am, max_gap, back)
        cores[w] = (sp[0][0], sp[-1][1])
    return cores


def silences(voiced, hop=HOP, min_sil=MIN_SIL):
    """Отрезки тишины ≥ min_sil по маске громкости → [(с, с)]."""
    out, start = [], None
    for i, v in enumerate(list(voiced) + [True]):
        if not v and start is None:
            start = i
        elif v and start is not None:
            if (i - start) * hop >= min_sil:
                out.append((start * hop, i * hop))
            start = None
    return out


def chunk_bounds(duration, sil, chunk=CHUNK, max_chunk=MAX_CHUNK):
    """Границы кусков: середина первой паузы после chunk секунд, но не дальше max_chunk."""
    mids = [(a + b) / 2 for a, b in sil]
    bounds, s = [0.0], 0.0
    while duration - s > max_chunk:
        nxt = next((m for m in mids if s + chunk <= m <= s + max_chunk), s + max_chunk)
        bounds.append(nxt)
        s = nxt
    bounds.append(duration)
    return list(zip(bounds, bounds[1:]))


def whisper_mid(w):
    """Опорная точка слова Whisper: растянутое слово (до 7 с) считаем по первой секунде."""
    return (w["start"] + min(w["end"], w["start"] + 1.0)) / 2


def heard_in(am, a, b, blank=0, inv=None):
    """Что модель слышит в кадрах [a, b): (буквы подряд без повторов, кадр первой, кадр последней)."""
    seq, first, last, prev = [], None, None, blank
    for f in range(a, b):
        c = int(am[f])
        if c != blank:
            first = f if first is None else first
            last = f
            if c != prev:
                seq.append(inv.get(c, "?") if inv else str(c))
        prev = c
    return "".join(seq), first, last


def pitched_share(x, a, b, sr=SR, win=0.03, hop=HOP, db=SPEECH_DB):
    """Доля звонких кадров (периодика 70–400 Гц) среди громких в [a, b) с.
    Голос — «э-э», мычание, слово — звонкий; вдох, щелчок мыши, клавиатура — нет."""
    import numpy as np
    loud = pitched = 0
    w = int(win * sr)
    for t in np.arange(a, b - win, hop):
        f = x[int(t * sr): int(t * sr) + w]
        f = f - f.mean()
        e = float((f ** 2).sum())
        if len(f) < w or 10 * np.log10(e / len(f) + 1e-12) < db:
            continue
        loud += 1
        ac = np.correlate(f, f, "full")[len(f) - 1:]
        pitched += ac[sr // 400: sr // 70 + 1].max() / e > 0.5
    return pitched / loud if loud else 0.0


def runs(mask, h0, h1, merge=RUN_MERGE):
    """Куски звука маски в кадрах [h0, h1): [(первый, после последнего, звучащих кадров)].
    Паузы короче merge с склеиваются: «эээ … э … э» перед словом — один кусок."""
    out, gap = [], round(merge / HOP)
    for k in range(max(0, h0), min(len(mask), h1)):
        if not mask[k]:
            continue
        if out and k - out[-1][1] < gap:
            out[-1] = (out[-1][0], k + 1, out[-1][2] + 1)
        else:
            out.append((k, k + 1, 1))
    return out


def gap_db(db):
    """Порог «звука» в промежутках между словами — от тишины самой записи. Шумодав OBS даёт
    в паузах цифровой ноль, и тихое «э» на −45 дБ — уже звук; у камеры фон выше — порог речи."""
    import numpy as np
    return min(SPEECH_DB, max(float(np.percentile(db, 10)) + 12, -55.0))


def marks(words, cores, am, voiced, fs, inv, blank=0, x=None, db=SPEECH_DB):
    """Метки между соседними выровненными словами → [{word, start, end, junk, heard, kind}].
    Промежуток делится на куски звука (runs); кусок с буквами — «слышу», без букв — «звук»
    (если звонкий: не вдох и не щелчок). Буквы без звука вокруг (тихая речь) — тоже «слышу»."""
    out = []

    def add(a, b, kind, what, txt, i):
        a, b = max(a, lo), min(b, hi)
        if b - a >= MIN_MARK:
            n = len(out) + 1
            out.append({"word": f"[?{n} {what} {b - a:.1f}с]", "start": round(a, 3), "end": round(b, 3),
                        "junk": n, "heard": txt, "kind": kind, "after": i})

    idx = [i for i in range(len(words)) if i in cores]
    for i, j in zip(idx, idx[1:]):
        if j != i + 1:                       # между ними невыровненное слово — не судим
            continue
        e0, s1 = cores[i][1] + 1, cores[j][0]
        if s1 <= e0:
            continue
        lo, hi = e0 * fs + TAIL - 0.02, s1 * fs - HEAD      # окно, где можно резать
        rr = runs(voiced, int(lo / HOP), int(hi / HOP))
        for r0, r1, cnt in rr:
            a, b = r0 * HOP, r1 * HOP
            txt, f0, f1 = heard_in(am, max(e0, int((a - 0.05) / fs)), min(s1, int((b + 0.05) / fs) + 1), blank, inv)
            if len(txt) >= MIN_LETTERS:
                add(min(a, f0 * fs - 0.04), max(b, (f1 + 1) * fs + 0.06), "heard", f"«{to_cyr(txt)}»", txt, i)
            elif cnt * HOP >= MIN_SOUND and (x is None or pitched_share(x, a, b, db=db) >= MIN_PITCHED):
                add(a, b, "sound", "звук", "", i)
        # буквы вне кусков звука — тихая речь ниже порога
        quiet = [f for f in range(e0, s1) if am[f] != blank
                 and not any(r0 * HOP - 0.05 <= f * fs < r1 * HOP + 0.05 for r0, r1, _ in rr)]
        if quiet:
            txt, f0, f1 = heard_in(am, quiet[0], quiet[-1] + 1, blank, inv)
            if len(txt) >= MIN_LETTERS:
                add(f0 * fs - 0.04, (f1 + 1) * fs + 0.06, "heard", f"«{to_cyr(txt)}»", txt, i)
    out.sort(key=lambda m: m["start"])
    for n, m in enumerate(out, 1):
        m["junk"] = n
        m["word"] = re.sub(r"^\[\?\d+", f"[?{n}", m["word"])
    return out


def load_audio(path):
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(SR),
                          "-f", "f32le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def run(audio_path, words_path, out_path, model_path):
    import numpy as np
    import onnxruntime
    from ctc_forced_aligner import VOCAB_DICT, MODEL_URL, ensure_onnx_model, generate_emissions, forced_align

    d = json.loads(Path(words_path).read_text(encoding="utf-8"))
    words = [dict(w) for w in d["words"] if (w.get("word") or "").strip() and "junk" not in w]
    x = load_audio(audio_path)
    dur = len(x) / SR
    n = len(x) // int(SR * HOP)
    rms = np.sqrt((x[: n * int(SR * HOP)].reshape(n, -1) ** 2).mean(1) + 1e-12)
    voiced = 20 * np.log10(rms) > SPEECH_DB

    # что модель слышит — самое долгое (≈ 1 мин на 5 мин звука); кеш рядом с выходом
    cache = Path(out_path).with_name(Path(audio_path).name + f".mms.{len(x)}.npy")
    if cache.exists():
        em = np.load(cache)
    else:
        if not Path(model_path).exists():
            print(f"качаю модель выравнивания (~1,3 ГБ, разово) → {model_path}", file=sys.stderr)
        ensure_onnx_model(str(model_path), MODEL_URL)
        em, _ = generate_emissions(onnxruntime.InferenceSession(str(model_path)), x, batch_size=4)
        np.save(cache, em)
    fs = dur / em.shape[0]                       # свой шаг кадра: у пакета он округлён вверх
    blank, star = VOCAB_DICT["<blank>"], len(VOCAB_DICT)
    inv = {v: k for k, v in VOCAB_DICT.items()}
    am = em[:, :-1].argmax(1)                    # что слышно, без служебной метки <star>

    toks = [[VOCAB_DICT[c] for c in letters(w["word"])] for w in words]
    cores, failed = {}, []
    bounds = chunk_bounds(dur, silences(voiced))
    for a, b in bounds:
        ids = [i for i, w in enumerate(words) if a <= whisper_mid(w) < b and toks[i]]
        if not ids:
            continue
        f0, f1 = max(0, int((a - MARGIN) / fs)), min(em.shape[0], int((b + MARGIN) / fs))
        targets, owner = [], []
        for i in ids:
            targets.append(star)
            owner.append(None)
            targets += toks[i]
            owner += [i] * len(toks[i])
        targets.append(star)
        owner.append(None)
        try:
            path, _ = forced_align(em[None, f0:f1], np.asarray([targets], dtype=np.int64), blank=blank)
        except Exception as e:  # кусок не сошёлся — оставляем время Whisper
            failed.append(f"{a:.0f}–{b:.0f} с: {e}")
            continue
        for i, (c0, c1) in cores_from_path(np.asarray(path).squeeze().tolist(), owner, blank, am[f0:f1],
                                           {i: toks[i] for i in ids}, max_gap=round(EDGE_GAP / fs),
                                           back=round(EDGE_BACK / fs)).items():
            cores[i] = (c0 + f0, c1 + f0)

    # порядок и здравый смысл: слово не раньше прошлого и не дальше 5 с от Whisper
    last = -1
    for i in range(len(words)):
        if i not in cores:
            continue
        c0, c1 = cores[i]
        if c0 <= last or abs((c0 + c1) / 2 * fs - whisper_mid(words[i])) > 5.0:
            del cores[i]
            continue
        last = c1
    for i, w in enumerate(words):
        if i in cores:
            w["start"] = round(max(0.0, cores[i][0] * fs - 0.02), 3)
            w["end"] = round((cores[i][1] + 1) * fs + 0.06, 3)
            w["aligned"] = True
    for i in range(1, len(words)):                 # без нахлёста: хвост прошлого до начала следующего
        if words[i - 1]["end"] > words[i]["start"] and words[i].get("aligned"):
            words[i - 1]["end"] = words[i]["start"]

    db = 20 * np.log10(rms)
    gdb = gap_db(db)
    mk = marks(words, cores, am, db > gdb, fs, inv, blank, x, db=gdb)
    merged, k = [], 0
    for i, w in enumerate(words):
        merged.append(w)
        while k < len(mk) and mk[k]["after"] == i:
            merged.append({kk: v for kk, v in mk[k].items() if kk != "after"})
            k += 1
    res = {"text": d.get("text", ""), "words": merged,
           "backend": f"{d.get('backend', 'whisper')}+align",
           "align": {"aligned": len(cores), "total": len(words), "chunks": len(bounds), "failed": failed}}
    Path(out_path).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    heard = sum(1 for m in mk if m["kind"] == "heard")
    print(f"выровнено {len(cores)} из {len(words)} слов, кусков {len(bounds)}"
          + (f" (не сошлись: {len(failed)})" if failed else "")
          + f"; меток: слышу {heard}, звук {len(mk) - heard} → {out_path}")


def default_out(words_path):
    p = Path(words_path)
    return p.with_name(p.name.replace(".words.json", "") + ".aligned.words.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio")
    ap.add_argument("words")
    ap.add_argument("-o", "--out")
    ap.add_argument("--model", default=str(MODEL))
    ap.add_argument("--_direct", action="store_true", help=argparse.SUPPRESS)
    args = ap.parse_args()
    out = args.out or str(default_out(args.words))
    if not args._direct:
        cmd = ["uv", "run", "-q"] + [x for dep in DEPS for x in ("--with", dep)] + [
            "python3", os.path.abspath(__file__), os.path.abspath(args.audio), os.path.abspath(args.words),
            "-o", os.path.abspath(out), "--model", args.model, "--_direct"]
        os.execvp("uv", cmd)
    run(args.audio, args.words, out, args.model)


if __name__ == "__main__":
    main()
