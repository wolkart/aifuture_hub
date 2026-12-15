"""Подключает сторожа ядра (core_watch.py) к Claude Code и Codex.

Запуск: python3 -I install_core_watch.py <мозг> --claude --codex   (--remove — отключить)
Чужие хуки и настройки не трогает, повторный запуск ничего не дублирует. Перед правкой рядом
остаётся копия <файл>.bak. Файл настроек с ошибкой в JSON не перезаписывает — останавливается."""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python3 -I не добавляет папку скрипта сам

from vaultlib import utf8_stdio, vault_arg, write_text

SCRIPT = Path(__file__).resolve().parent / "core_watch.py"
OURS = ("core_watch.py", "core-watch")


def targets() -> dict:
    """Программа → (файл настроек, какие инструменты записи слушать)."""
    home = Path.home()
    return {"claude": (home / ".claude" / "settings.json", "Write|Edit|MultiEdit"),
            "codex": (home / ".codex" / "hooks.json", "apply_patch|Edit|Write")}


def command(vault: Path) -> str:
    # путь через ~/.agents, а не настоящий: обновление скилла обновляет и сторожа
    installed = Path.home() / ".agents" / "skills" / "second-brain" / "scripts" / "core_watch.py"
    script = installed if installed.is_file() else SCRIPT
    python = "python" if os.name == "nt" else "python3"
    return f'{python} -I "{script.as_posix()}" "{vault.as_posix()}"'


def is_ours(hook: dict) -> bool:
    return any(name in str(hook.get("command", "")) for name in OURS)


def updated(config: dict, matcher: str, cmd) -> dict:
    """Настройки без прежнего сторожа и, если cmd задан, с новым."""
    config = json.loads(json.dumps(config))
    groups = []
    for g in config.get("hooks", {}).get("PostToolUse", []):
        rest = [h for h in g.get("hooks", []) if not is_ours(h)]
        if rest or not g.get("hooks"):
            groups.append(dict(g, hooks=rest) if g.get("hooks") else g)
    if cmd:
        groups.append({"matcher": matcher, "hooks": [{"type": "command", "command": cmd, "timeout": 5}]})
    hooks = config.setdefault("hooks", {})
    if groups:
        hooks["PostToolUse"] = groups
    else:
        hooks.pop("PostToolUse", None)
    if not hooks:
        del config["hooks"]
    return config


def apply(path: Path, matcher: str, cmd) -> str:
    old = {}
    if path.is_file():
        text = path.read_text(encoding="utf-8-sig")
        if text.strip():
            try:
                old = json.loads(text)
            except ValueError as e:
                raise SystemExit(f"{path}: ошибка в JSON ({e}). Ничего не изменил — сначала почини файл.")
    new = updated(old, matcher, cmd)
    if new == old:
        return "без изменений"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    write_text(path, json.dumps(new, ensure_ascii=False, indent=2) + "\n")
    return "подключён" if cmd else "отключён"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Подключить сторожа ядра мозга")
    ap.add_argument("vault")
    ap.add_argument("--claude", action="store_true")
    ap.add_argument("--codex", action="store_true")
    ap.add_argument("--remove", action="store_true", help="отключить сторожа")
    utf8_stdio()
    a = ap.parse_args(argv)
    if not (a.claude or a.codex):
        ap.error("назови программу: --claude и/или --codex")
    cmd = None if a.remove else command(vault_arg(a.vault))
    for name, (path, matcher) in targets().items():
        if getattr(a, name):
            print(f"{name}: {apply(path, matcher, cmd)} — {path}")


if __name__ == "__main__":
    sys.exit(main())
