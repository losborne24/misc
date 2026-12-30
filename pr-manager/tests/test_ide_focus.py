from pathlib import Path
import json
import shutil
import subprocess

import pytest

from pr_manager import ide
from pr_manager.errors import ManagerError


@pytest.mark.parametrize("name", ["vscode", "intellij"])
def test_focus_passes_only_ide_and_workspace_label(monkeypatch, name):
    calls = []
    monkeypatch.setattr(ide.sys, "platform", "darwin")
    monkeypatch.setattr(ide, "require_command", lambda command: None)
    monkeypatch.setattr(ide, "run", lambda args: calls.append(args))
    ide.focus_pr_view(name, Path('/a path/with "quotes"/1618'))
    assert calls == [["osascript", str(Path(ide.__file__).with_name("focus_pr_view.applescript")), name, "1618"]]
    assert Path(calls[0][1]).is_file()


@pytest.mark.parametrize("platform,name", [("linux", "vscode"), ("win32", "intellij"), ("darwin", "opencode")])
def test_focus_skips_other_platforms_and_opencode(monkeypatch, platform, name):
    monkeypatch.setattr(ide.sys, "platform", platform)
    monkeypatch.setattr(ide, "run", lambda args: pytest.fail("UI automation should not run"))
    ide.focus_pr_view(name, Path("/workspace/1618"))


def test_focus_error_warns_without_failing_launch(monkeypatch, capsys):
    monkeypatch.setattr(ide.sys, "platform", "darwin")
    monkeypatch.setattr(ide, "require_command", lambda command: None)
    def fail(args):
        raise ManagerError("Accessibility permission is missing")
    monkeypatch.setattr(ide, "run", fail)
    ide.focus_pr_view("vscode", Path("/workspace/1618"))
    assert "vscode opened, but its PR sidebar could not be selected" in capsys.readouterr().err


@pytest.mark.parametrize("name", ["vscode", "intellij", "opencode"])
def test_launch_then_focus(env, monkeypatch, name):
    events = []
    def launch(args, **kwargs):
        events.append("launch")
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(ide.subprocess, "run", launch)
    monkeypatch.setattr(ide, "focus_pr_view", lambda ide_name, path: events.append((ide_name, path)))
    path = Path("/workspace/1618")
    ide.launch(env.config, name, path)
    assert events == ["launch", (name, path)]


def test_failed_launcher_does_not_focus(env, monkeypatch):
    monkeypatch.setattr(ide.subprocess, "run", lambda args, **kwargs: subprocess.CompletedProcess(args, 1))
    monkeypatch.setattr(ide, "focus_pr_view", lambda *args: pytest.fail("Failed launch must not focus"))
    with pytest.raises(ManagerError, match="Workspace was preserved"):
        ide.launch(env.config, "vscode", Path("/workspace/1618"))


@pytest.mark.skipif(not shutil.which("osacompile"), reason="macOS AppleScript compiler required")
def test_sidebar_script_compiles_without_running(tmp_path):
    script = Path(ide.__file__).with_name("focus_pr_view.applescript")
    result = subprocess.run(["osacompile", "-o", str(tmp_path / "focus.scpt"), str(script)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(not shutil.which("osascript"), reason="macOS AppleScript required")
@pytest.mark.parametrize("title,expected", [
    ("1618", True),
    ("1618 – README.md [og-ui]", True),
    ("kpi-change.ts — 1618", True),
    ("kpi-change.ts — 1618, other — OtherProject", True),
    ("kpi-change.ts — 16180", False),
    ("other — 61618", False),
    ("file1618.ts — unrelated", False),
])
def test_workspace_title_matching_does_not_confuse_pr_numbers(title, expected):
    script = Path(ide.__file__).with_name("focus_pr_view.applescript").read_text()
    # Exercise the pure handler only: no IDE, keyboard events or UI changes.
    handler = script.split("on run argv", 1)[0]
    source = handler + f'\nreturn matchesWorkspace({json.dumps(title, ensure_ascii=False)}, "1618")'
    result = subprocess.run(["osascript", "-e", source], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == str(expected).lower()
