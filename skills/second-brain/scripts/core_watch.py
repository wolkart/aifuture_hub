"""Сторож ядра мозга — хук PostToolUse для Claude Code и Codex.

Программа сама запускает его после каждой записи файла. Модель он не вызывает и токенов почти не
тратит: смотрит, куда агент записал, и, если это касается ядра, возвращает ему короткое
напоминание. Ядро правит сам агент, в этом же окне.

- Запись в projects/<Проект>/ или «Обо мне» → сверить ядро. Один раз за окно на проект.
- Запись в само Ядро.md → проверить размер.
- Запись в память Claude Code → факты о делах человека живут в мозге. Один раз за окно.

Запуск: python3 -I core_watch.py <мозг>, данные хука — на входе. Подключает install_core_watch.py.
Любая ошибка проглатывается: хук не должен мешать работе."""
import json
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

CORE_NAME = "Ядро.md"
LIMIT_WORDS = 700
PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.M)


def nfc(s: str) -> str:
    return unicodedata.normalize("NFC", s)


def state_dir() -> Path:
    return Path.home() / ".agents" / "state" / "core-watch"


def seen_before(session: str, key: str) -> bool:
    """True, если в этом окне по этому ключу уже напоминали. Иначе запоминает ключ."""
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for old in folder.glob("*.txt"):  # окна старше недели уже не нужны
        try:
            if now - old.stat().st_mtime > 7 * 86400:
                old.unlink()
        except OSError:
            pass
    f = folder / (re.sub(r"[^A-Za-z0-9_-]", "_", session or "nosession") + ".txt")
    if f.exists() and key in f.read_text(encoding="utf-8").splitlines():
        return True
    with open(f, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(key + "\n")
    return False


def count_words(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    return len(re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S).split())


def written_paths(data: dict) -> list:
    """Куда записал агент. Claude Code кладёт путь в file_path, Codex — внутрь текста патча."""
    ti = data.get("tool_input") or {}
    if isinstance(ti, str):
        ti = {"command": ti}
    found = [ti[k] for k in ("file_path", "path", "filePath") if isinstance(ti.get(k), str) and ti[k]]
    for k in ("command", "input", "patch"):
        if isinstance(ti.get(k), str) and "*** Begin Patch" in ti[k]:
            found += PATCH_FILE.findall(ti[k])
    cwd = data.get("cwd") or os.getcwd()
    out = []
    for raw in found:
        p = os.path.realpath(os.path.join(cwd, os.path.expanduser(raw)))
        if p not in out:
            out.append(p)
    return out


def message_for(path: str, vault: Path, session: str):
    p = nfc(Path(path).as_posix())
    root = nfc(Path(os.path.realpath(vault)).as_posix())
    core = f"{root}/{CORE_NAME}"
    if p == core:
        n = count_words(Path(path))
        if n > LIMIT_WORDS:
            return (f"Сторож ядра: в {core} {n} слов, лимит {LIMIT_WORDS}. Сожми его в этом же ответе: "
                    "подробности и историю — в карточки проектов, в ядре оставь строку и ссылку.")
        return None
    if p.startswith(root + "/"):
        parts = p[len(root) + 1:].split("/")
        if parts[0] == "projects" and len(parts) > 2:
            key = "project:" + parts[1]
        elif parts == ["About Me.md"]:
            key = "about-me"
        else:
            return None
        if seen_before(session, key):
            return None
        return (f"Сторож ядра: ты записал во второй мозг ({'/'.join(parts)}). Если это новое решение или "
                "факт о деле (цена, статус, направление, название) — в этом же ответе, сам, не спрашивая: "
                f"1) поправь строку проекта в {core}, если она изменилась; "
                "2) старое, что противоречит новому, не стирай, а пометь «заменено ГГГГ-ММ-ДД → где новое». "
                "Для ядра ничего не изменилось — ничего не делай и не упоминай это.")
    if "/.claude/projects/" in p and "/memory/" in p and p.endswith(".md"):
        if seen_before(session, "claude-memory"):
            return None
        return ("Сторож ядра: ты записал в память Claude Code. Она — о том, как работать. Если это факт о "
                f"делах человека (цена, решение, статус), его место — карточка проекта в {root}, "
                "а в памяти — ссылка. Если это правило работы — ничего не делай.")
    return None


def main(argv=None) -> None:
    args = sys.argv[1:] if argv is None else argv
    vault = Path(os.path.expanduser(args[0]))
    data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    msgs = []
    for p in written_paths(data):
        m = message_for(p, vault, data.get("session_id", ""))
        if m and m not in msgs:
            msgs.append(m)
    if msgs:  # ensure_ascii: на Windows вывод не в UTF-8, а в JSON с \uXXXX кодировка не важна
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                 "additionalContext": "\n".join(msgs)}}))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
