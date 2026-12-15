"""Сторож ядра: напоминает после записи в карточку, молчит в остальное время и никогда не падает."""
import json
import os
import subprocess
import sys
import unicodedata

import pytest

from conftest import SCRIPTS, write


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def watch(home, vault, data, raw=None):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    stdin = raw if raw is not None else json.dumps(data, ensure_ascii=False).encode("utf-8")
    r = subprocess.run([sys.executable, "-I", str(SCRIPTS / "core_watch.py"), str(vault)],
                       input=stdin, capture_output=True, env=env)
    assert r.returncode == 0, r.stderr
    assert not r.stderr, r.stderr
    out = r.stdout.decode("ascii").strip()
    return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""


def wrote(path, session="s1"):
    return {"session_id": session, "tool_name": "Write", "tool_input": {"file_path": str(path)}}


def test_card_reminds_once_per_project(home, vault):
    card = vault / "projects" / "Бот" / "Бот.md"
    first = watch(home, vault, wrote(card))
    assert "projects/Бот/Бот.md" in first and "Ядро.md" in first and "заменено" in first
    assert watch(home, vault, wrote(card)) == ""
    assert watch(home, vault, wrote(vault / "projects/Сайт студии/План.md"))      # другой проект
    assert watch(home, vault, wrote(card, session="s2"))                           # другое окно


def test_about_me_reminds(home, vault):
    assert "About Me.md" in watch(home, vault, wrote(vault / "About Me.md"))


@pytest.mark.parametrize("rel", ["wiki/Заметка.md", "raw/входящее/x.md", "index.md", "journal/День.md"])
def test_other_folders_are_silent(home, vault, rel):
    assert watch(home, vault, wrote(write(vault, rel, "текст\n"))) == ""


def test_outside_vault_is_silent(home, vault, tmp_path):
    assert watch(home, vault, wrote(tmp_path / "projects" / "Бот" / "Бот.md")) == ""


def test_core_size(home, vault):
    core = write(vault, "Ядро.md", "---\ntype: core\n---\n" + "слово " * 700)
    assert watch(home, vault, wrote(core)) == ""
    write(vault, "Ядро.md", "---\ntype: core\n---\n" + "слово " * 701)
    assert "701" in watch(home, vault, wrote(core))


def test_codex_patch(home, vault):
    patch = "*** Begin Patch\n*** Update File: projects/Бот/Бот.md\n@@\n-а\n+б\n*** End Patch"
    data = {"session_id": "c", "cwd": str(vault), "tool_name": "apply_patch", "tool_input": {"command": patch}}
    assert "projects/Бот/Бот.md" in watch(home, vault, data)


def test_claude_memory(home, vault):
    note = home / ".claude" / "projects" / "x" / "memory" / "price.md"
    assert "память Claude Code" in watch(home, vault, wrote(note))


def test_decomposed_name(home, vault):
    """Мак отдаёт «й» разложенной (NFD) — сторож узнаёт тот же файл."""
    path = unicodedata.normalize("NFD", str(vault / "projects" / "Сайт студии" / "Новый.md"))
    assert "Сайт студии" in watch(home, vault, wrote(path))


@pytest.mark.parametrize("raw", [b"", b"not json", b"[]", b'{"tool_input": null}', b'{"tool_input": {"file_path": 5}}'])
def test_garbage_is_silent(home, vault, raw):
    assert watch(home, vault, None, raw=raw) == ""
