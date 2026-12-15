"""Установка сторожа: чужие настройки целы, повтор ничего не дублирует, битый файл не перезаписан."""
import json
import os
import subprocess
import sys

import pytest

from conftest import SCRIPTS

OTHER = {"model": "opus", "hooks": {
    "Stop": [{"matcher": "", "hooks": [{"type": "command", "command": "echo конец"}]}],
    "PostToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "echo чужой"}]}]}}


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    h.mkdir()
    return h


def install(home, vault, *flags):
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    return subprocess.run([sys.executable, "-I", str(SCRIPTS / "install_core_watch.py"), str(vault), *flags],
                          capture_output=True, text=True, encoding="utf-8", env=env)


def settings(home):
    return home / ".claude" / "settings.json"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ours(config):
    return [(g["matcher"], h) for g in config.get("hooks", {}).get("PostToolUse", []) for h in g["hooks"]
            if "core" in h["command"] and "watch" in h["command"]]


def put(home, text):
    settings(home).parent.mkdir(parents=True, exist_ok=True)
    settings(home).write_text(text, encoding="utf-8")


def test_fresh_both(home, vault):
    r = install(home, vault, "--claude", "--codex")
    assert r.returncode == 0, r.stderr
    (m1, h1), = ours(load(settings(home)))
    (m2, _), = ours(load(home / ".codex" / "hooks.json"))
    assert "Write" in m1 and "apply_patch" in m2
    assert vault.as_posix() in h1["command"] and h1["timeout"] == 5


def test_only_named_program(home, vault):
    assert install(home, vault, "--claude").returncode == 0
    assert not (home / ".codex").exists()


def test_keeps_other_settings_and_backup(home, vault):
    put(home, json.dumps(OTHER, ensure_ascii=False))
    assert install(home, vault, "--claude").returncode == 0
    new = load(settings(home))
    assert new["model"] == "opus" and new["hooks"]["Stop"] == OTHER["hooks"]["Stop"]
    assert OTHER["hooks"]["PostToolUse"][0] in new["hooks"]["PostToolUse"]
    assert len(ours(new)) == 1
    assert load(settings(home).with_name("settings.json.bak")) == OTHER


def test_repeat_changes_nothing(home, vault):
    install(home, vault, "--claude")
    before = settings(home).read_bytes()
    r = install(home, vault, "--claude")
    assert "без изменений" in r.stdout and settings(home).read_bytes() == before


def test_replaces_old_guard(home, vault):
    """Сторож, поставленный руками до появления в скилле, заменяется, а не работает вторым."""
    put(home, json.dumps({"hooks": {"PostToolUse": [
        {"matcher": "Write", "hooks": [{"type": "command", "command": "/x/.agents/bin/core-watch"}]}]}}))
    install(home, vault, "--claude")
    (_, h), = ours(load(settings(home)))
    assert "core_watch.py" in h["command"]


def test_remove(home, vault):
    put(home, json.dumps(OTHER, ensure_ascii=False))
    install(home, vault, "--claude")
    assert install(home, vault, "--claude", "--remove").returncode == 0
    assert load(settings(home)) == OTHER


def test_broken_json_is_not_overwritten(home, vault):
    put(home, '{"model": "opus",}')
    r = install(home, vault, "--claude")
    assert r.returncode != 0 and "Ничего не изменил" in r.stderr
    assert settings(home).read_text(encoding="utf-8") == '{"model": "opus",}'


def test_installed_command_works(home, vault):
    """Команда из настроек запускается как есть — так её запустит программа."""
    install(home, vault, "--claude")
    (_, h), = ours(load(settings(home)))
    data = json.dumps({"tool_input": {"file_path": str(vault / "projects" / "Бот" / "Бот.md")}})
    env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
    r = subprocess.run(h["command"], shell=True, input=data.encode("utf-8"), capture_output=True, env=env)
    assert b"additionalContext" in r.stdout, r.stderr
