#!/usr/bin/env python3
"""Образцы шаблонов → видео для каталога. Только stdlib (+ HyperFrames и ffmpeg для рендера).

  samples.py render [--library <папка>] [--settings <reel.settings.json>]
                    [--modules a.py,b.py] [--only id,id] [--force] [--quality draft|standard|high]

Образец — шаблон с примерным текстом: посмотреть в каталоге, как он выглядит, и заказать
«№N, но с моим текстом». Список — <библиотека>/_образцы/samples.json:

  {"version": 1, "samples": [
    {"id": "card-tgbot", "source": "card", "template": "tgbot", "title": "…", "when": "…",
     "tags": […], "duration": 4.5, "slots": {…}},
    {"id": "wide-number", "source": "scene", "template": "wide_number", "title": "…", "slots": {…}}]}

  source "card"  — карточка /reel (cards.TEMPLATES): кадр 1080×1920 на тёмном фоне темы, карточка
                   входит на 0,15 с и уходит в конце. Якоря в слотах — только секунды. Свои шаблоны
                   (модули, которые дописывают cards.TEMPLATES) подключаются через --modules.
  source "scene" — шаблон из templates/ (scene.py): всегда раскладка full — overlay в браузере не
                   играет; родная раскладка уходит в meta.json.

Результат — <библиотека>/_образцы/<id>/: index.html (проект), <id>.mp4, <id>-preview.png и
meta.json (hash, duration, size, layout, events). В index.json образцы не пишутся никогда: /reel
берёт оттуда вставки по словам и вставил бы заглушку. Образец с тем же хешем и готовым mp4 не
перерендеривается (--force — всё заново). Сломанный образец не останавливает остальные.
В конце каталог пересобирается.
"""
import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "reel" / "scripts"))
sys.path.insert(0, str(HERE.parent / "templates"))
sys.path.insert(0, str(HERE))

import _common     # noqa: E402  (templates/)
import cards       # noqa: E402  (reel/scripts/)
import catalog     # noqa: E402
import hf          # noqa: E402  (reel/scripts/)
import library     # noqa: E402
import scene       # noqa: E402
import settings    # noqa: E402  (reel/scripts/)

CARD_IN = 0.15       # карточка входит
CARD_TAIL = 0.1      # и уходит за столько до конца
CARD_DUR = 4.0


def sample_hash(sample):
    return hashlib.sha1(json.dumps(sample, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def load_modules(paths):
    """Свои шаблоны карточек: модуль при импорте дописывает cards.TEMPLATES. Папка модуля — в sys.path
    (модули импортируют друг друга)."""
    loaded = []
    for raw in paths:
        p = Path(raw).expanduser().resolve()
        if str(p.parent) not in sys.path:
            sys.path.insert(0, str(p.parent))
        spec = importlib.util.spec_from_file_location(p.stem, p)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[p.stem] = mod
        spec.loader.exec_module(mod)
        loaded.append(mod)
    return loaded


def _at(v):
    """Якорь слота в образце — секунда (у образца нет расшифровки, слов не бывает)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        raise ValueError(f"якорь «{v}»: в образце только секунды") from None


def last_anchor(obj, key=None):
    """Самый поздний момент в слотах: числа на ключах at, *_at, *_from, *_to (во вложенных тоже)."""
    if isinstance(obj, dict):
        return max([last_anchor(v, k) for k, v in obj.items()] + [0.0])
    if isinstance(obj, list):
        return max([last_anchor(v, key) for v in obj] + [0.0])
    if key and (key == "at" or key.endswith(("_at", "_from", "_to"))) \
            and isinstance(obj, (int, float)) and not isinstance(obj, bool):
        return float(obj)
    return 0.0


def card_preview_t(slots, dur):
    """Кадр-обложка: карточка уже собрана — после последнего якоря, но до ухода; якорей нет — 0,6 длины."""
    last = last_anchor(slots)
    if not last:
        return round(dur * 0.6, 2)
    return round(min(dur - CARD_TAIL - 0.3, last + 0.35), 2)


def build_card_project(sample, theme, out_dir):
    """Карточка /reel на тёмном фоне темы → index.html в out_dir. → meta (без hash)."""
    out_dir = Path(out_dir)
    dur = float(sample.get("duration") or CARD_DUR)
    files = []
    css, body, js = cards.build([{"id": "c1", "template": sample["template"], "a": CARD_IN,
                                  "b": dur - CARD_TAIL, "slots": sample.get("slots") or {}}],
                                _at, theme, files=files)
    fonts = hf.setup_project(out_dir, theme, extra=files)
    bg = theme["bg_dark"]
    page = hf.page(css, "\n".join(body), "\n".join(js), dur, fonts,
                   bg=f"linear-gradient(180deg, {bg[0]} 0%, {bg[-1]} 100%)")
    (out_dir / "index.html").write_text(page, encoding="utf-8")
    return {"duration": dur, "size": [hf.W, hf.H], "layout": "full",
            "preview_t": card_preview_t(sample.get("slots") or {}, dur),
            "events": [{"t": CARD_IN, "what": "карточка появляется"},
                       {"t": round(dur - CARD_TAIL - 0.16, 2), "what": "карточка уходит"}]}


def build_scene_project(sample, theme, out_dir, base):
    """Шаблон templates/ → index.html в out_dir (раскладка full). base — от чего считать относительные
    пути картинок в слотах (папка samples.json). → meta (без hash)."""
    tpl = scene.load_template(sample["template"])
    slots = _common.merge_slots(tpl.SLOTS, scene.resolve_paths(sample.get("slots") or {}, Path(base)))
    built = scene.write_project(tpl, slots, theme, Path(out_dir), sample.get("theme"), layout="full")
    return {"duration": built["duration"], "size": list(built["size"]),
            "layout": getattr(tpl, "DEFAULT_LAYOUT", "full"), "preview_t": built["preview_t"],
            "events": built["events"]}


def hf_render(project_dir, mp4, preview_t, preview, quality=None):
    hf.render(project_dir, mp4, "mp4", quality)
    subprocess.run(scene.preview_cmd(mp4, preview_t, preview), check=True)


def render_sample(sample, theme, lib, renderer=None, force=False):
    """Один образец → _образцы/<id>/. → "rendered" | "skipped"."""
    id_ = sample["id"]
    root = Path(lib) / catalog.SAMPLES
    out_dir = root / id_
    mp4, meta_p = out_dir / f"{id_}.mp4", out_dir / "meta.json"
    h = sample_hash(sample)
    if not force and mp4.exists() and meta_p.exists() and \
            json.loads(meta_p.read_text(encoding="utf-8")).get("hash") == h:
        return "skipped"
    out_dir.mkdir(parents=True, exist_ok=True)
    if sample.get("source") == "scene":
        meta = build_scene_project(sample, theme, out_dir, root)
    else:
        meta = build_card_project(sample, theme, out_dir)
    (renderer or hf_render)(out_dir, mp4, meta["preview_t"], out_dir / f"{id_}-preview.png")
    meta["hash"] = h
    catalog.write_json(meta_p, meta)
    return "rendered"


def render_all(items, theme, lib, renderer=None, force=False):
    res = {"rendered": [], "skipped": [], "errors": []}
    for smp in items:
        try:
            res[render_sample(smp, theme, lib, renderer, force)].append(smp["id"])
        except Exception as e:   # noqa: BLE001 — сломанный образец не останавливает остальные
            res["errors"].append((smp.get("id", "?"), f"{type(e).__name__}: {e}"))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="отрендерить образцы из _образцы/samples.json")
    r.add_argument("--library")
    r.add_argument("--settings")
    r.add_argument("--modules", default="", help="свои шаблоны карточек: файлы .py через запятую")
    r.add_argument("--only", default="", help="только эти id через запятую")
    r.add_argument("--force", action="store_true", help="рендерить и неизменившиеся")
    r.add_argument("--quality", choices=("draft", "standard", "high"))
    args = ap.parse_args(argv)

    lib = library.resolve_library(args.library, args.settings)
    src = lib / catalog.SAMPLES / "samples.json"
    if not src.exists():
        raise SystemExit(f"нет {src}")
    items = json.loads(src.read_text(encoding="utf-8")).get("samples") or []
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    if only:
        items = [s for s in items if s.get("id") in only]
    load_modules([m.strip() for m in args.modules.split(",") if m.strip()])
    theme = (settings.load(args.settings) or settings.default())["theme"]

    def renderer(project_dir, mp4, preview_t, preview):
        print(f"  ▸ {mp4.stem}", flush=True)
        hf_render(project_dir, mp4, preview_t, preview, args.quality)

    res = render_all(items, theme, lib, renderer, args.force)
    print(f"Образцы: отрендерено {len(res['rendered'])}, без изменений {len(res['skipped'])}, "
          f"ошибок {len(res['errors'])} → {lib / catalog.SAMPLES}")
    for id_, err in res["errors"]:
        print(f"  ✗ {id_}: {err}")
    html = library.refresh_catalog(lib)
    if html:
        print(f"Каталог: {html}")
    return 1 if res["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
