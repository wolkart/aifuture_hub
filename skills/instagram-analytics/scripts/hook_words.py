#!/usr/bin/env python3
"""hook_words: тянет ли слово в начале ролика — по выгрузке аккаунта. Только stdlib.

Зачем: хук из базы подгоняют под тему, подставляя своё слово. Проверить это
слово по своей выгрузке — секунды, но без готовой команды проверку пропускают
и узнают о провале от автора. Скрипт печатает строку `по выгрузке: …`, которую
вписывают рядом с `изменено:` у хука.

Слово ищется в начале ролика: заголовок + текст обложки + первые HEAD знаков
транскрипта. Подпись не смотрится: она часто шаблонная и о хуке не говорит.
Слово — основа без окончания («бесплатн», «автоматизац»), ищется с начала
слова: «бот» найдёт «бота» и «ботов», но не «разработчик» и «работа». Звёздочка
впереди — искать и внутри слова: «*вайб» найдёт «завайбкодить». Без учёта
регистра, «ё» = «е».

Рилсы меряются просмотрами, карусели и посты — лайками, каждый тип против
медианы своего типа у того же аккаунта (как в scout). Меньше MIN_GROUP
роликов — «мало», это не закономерность (evidence-law).

    python3 hook_words.py <export.csv> бесплатн автоматизац вайб
    python3 hook_words.py <export.csv> бесплатн --type carousel
    python3 hook_words.py <export.csv> бесплатн --full   # весь транскрипт
"""
import argparse
import csv
import re
import statistics
import sys

MIN_GROUP = 5
HEAD = 200
TOP_N = 3

TYPES = {
    # тип: (метрика, формы слова для 1 / 2–4 / 5+)
    "reel": ("views", ("рилс", "рилса", "рилсов")),
    "carousel": ("likes", ("карусель", "карусели", "каруселей")),
    "post": ("likes", ("пост", "поста", "постов")),
}


def norm(text):
    return (text or "").lower().replace("ё", "е")


def plural(n, forms):
    n = abs(n)
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def fmt_int(x):
    return f"{int(round(x)):,}".replace(",", " ")


def fmt_ratio(x):
    return f"×{x:.1f}".replace(".", ",")


def pattern(word):
    """Основа ищется с начала слова; «*основа» — где угодно внутри слова."""
    w = norm(word).strip()
    if w.startswith("*"):
        return re.compile(re.escape(w.lstrip("*")))
    return re.compile(r"(?<![0-9a-zа-я])" + re.escape(w))


def head_text(row, head=HEAD, full=False):
    transcript = row.get("transcript") or ""
    if not full:
        transcript = transcript[:head]
    return norm(" ".join([row.get("title") or "", row.get("cover_text") or "", transcript]))


def load(path, kind):
    metric = TYPES[kind][0]
    with open(path, encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("type") == kind]
    return [r for r in rows if (r.get(metric) or "").strip().isdigit()]


def check(rows, word, kind="reel", head=HEAD, full=False):
    """Сводка по одному слову: n, медиана совпавших, медиана аккаунта, кратность, примеры."""
    metric = TYPES[kind][0]
    base = [int(r[metric]) for r in rows]
    rx = pattern(word)
    hits = [r for r in rows if rx.pattern and rx.search(head_text(r, head, full))]
    vals = [int(r[metric]) for r in hits]
    account = statistics.median(base) if base else 0
    median = statistics.median(vals) if vals else None
    top = sorted(hits, key=lambda r: -int(r[metric]))[:TOP_N]
    return {
        "word": word,
        "kind": kind,
        "n": len(hits),
        "total": len(rows),
        "median": median,
        "account": account,
        "ratio": (median / account) if (median is not None and account) else None,
        "top": [(r.get("date", "")[:10], int(r[metric]),
                 " ".join(((r.get("transcript") or r.get("cover_text") or r.get("title") or "")[:90]).split()))
                for r in top],
    }


def line(res):
    """Строка `по выгрузке: …` для пакета хуков."""
    forms = TYPES[res["kind"]][1]
    w = f"«{res['word']}»"
    if res["n"] == 0:
        return f"по выгрузке: {w} — данных нет (0 из {res['total']} {plural(res['total'], forms)})"
    what = f"{res['n']} {plural(res['n'], forms)}"
    if res["n"] == 1:
        stat = fmt_int(res["median"])
    else:
        stat = f"медиана {fmt_int(res['median'])}"
    rel = f"{fmt_ratio(res['ratio'])} к аккаунту {fmt_int(res['account'])}" if res["ratio"] is not None else "медиана аккаунта неизвестна"
    out = f"по выгрузке: {w} — {what}, {stat} ({rel})"
    if res["n"] < MIN_GROUP:
        out += f" · мало, n < {MIN_GROUP}: пока похоже, не закономерность"
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Тянет ли слово в начале ролика — по выгрузке аккаунта (export.csv).")
    ap.add_argument("export", help="export.csv из instagram-analytics")
    ap.add_argument("words", nargs="+", help="основы слов без окончаний, с начала слова: бесплатн автоматизац; *вайб — и внутри слова")
    ap.add_argument("--type", dest="kind", choices=sorted(TYPES), default="reel")
    ap.add_argument("--head", type=int, default=HEAD, help=f"сколько знаков транскрипта считать началом (по умолчанию {HEAD})")
    ap.add_argument("--full", action="store_true", help="искать по всему транскрипту")
    args = ap.parse_args(argv)

    try:
        rows = load(args.export, args.kind)
    except FileNotFoundError:
        print(f"нет файла: {args.export}", file=sys.stderr)
        return 2
    if not rows:
        print(f"в выгрузке нет роликов типа {args.kind}", file=sys.stderr)
        return 1

    forms = TYPES[args.kind][1]
    dates = sorted(r.get("date", "")[:10] for r in rows if r.get("date"))
    account = statistics.median(int(r[TYPES[args.kind][0]]) for r in rows)
    where = "весь транскрипт" if args.full else f"заголовок + обложка + первые {args.head} знаков транскрипта"
    span = f", {dates[0]} → {dates[-1]}" if dates else ""
    print(f"Аккаунт: {len(rows)} {plural(len(rows), forms)}{span}, медиана {fmt_int(account)}. Ищу: {where}.")
    for word in args.words:
        res = check(rows, word, args.kind, args.head, args.full)
        print()
        print(line(res))
        for date, value, start in res["top"]:
            print(f"  {date}  {fmt_int(value)}  {start}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
