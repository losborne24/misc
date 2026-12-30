import importlib.util
from pathlib import Path
import plistlib
import shutil
import subprocess

import pytest


SCRIPT = Path(__file__).parents[1] / "macos/prepare_shortcuts.py"
spec = importlib.util.spec_from_file_location("prepare_shortcuts", SCRIPT)
shortcuts = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shortcuts)


def test_all_actions_and_interactive_cleanup():
    assert len(shortcuts.ACTIONS) == 4
    assert shortcuts.ACTIONS["PR - Clean All"] == ["clean", "--all"]
    for name, arguments in shortcuts.ACTIONS.items():
        script = shortcuts.applescript(Path("/a path/it's/pr"), arguments)
        assert 'tell application "Terminal"' in script
        assert "activate" in script
        assert "do script" in script
        assert "/a path/" in script
        assert "DELETE" not in script and "yes" not in script
        data = plistlib.loads(plistlib.dumps(shortcuts.workflow(name, script)))
        action = data["WFWorkflowActions"][0]
        assert action["WFWorkflowActionIdentifier"] == "is.workflow.actions.runapplescript"
        assert action["WFWorkflowActionParameters"]["Script"] == script


def test_generation_signs_without_running_or_importing(tmp_path, monkeypatch):
    pr = tmp_path / "pr"
    pr.touch()
    output = tmp_path / "generated"
    monkeypatch.setattr(shortcuts.sys, "platform", "darwin")
    monkeypatch.setattr(shortcuts.shutil, "which", lambda name: "/usr/bin/shortcuts")
    calls = []
    def fake_run(args, **kwargs):
        calls.append(args)
        if args[-1] == "--help":
            return subprocess.CompletedProcess(args, 0, "Local GitHub PR workspaces")
        assert args[:4] == ["shortcuts", "sign", "--mode", "anyone"]
        source = Path(args[args.index("--input") + 1])
        destination = Path(args[args.index("--output") + 1])
        assert plistlib.loads(source.read_bytes())["WFWorkflowActions"]
        destination.write_bytes(b"signed-test-data")
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    shortcuts.prepare(pr, output)
    assert len(list(output.glob("*.shortcut"))) == 4
    assert len(list(output.glob("*.applescript"))) == 4
    assert len(calls) == 5
    with pytest.raises(ValueError, match="overwrite"):
        shortcuts.prepare(pr, output)


def test_reject_builtin_pr(tmp_path, monkeypatch):
    pr = tmp_path / "pr"
    pr.touch()
    monkeypatch.setattr(shortcuts.sys, "platform", "darwin")
    monkeypatch.setattr(shortcuts.shutil, "which", lambda name: "/usr/bin/shortcuts")
    monkeypatch.setattr(shortcuts.subprocess, "run", lambda *args, **kwargs:
                        subprocess.CompletedProcess(args, 0, "usage: pr printing utility"))
    with pytest.raises(ValueError, match="not the PR manager"):
        shortcuts.prepare(pr, tmp_path / "output")


def test_scripts_only_needs_neither_signing_nor_icloud(tmp_path, monkeypatch):
    pr = tmp_path / "pr"
    pr.touch()
    monkeypatch.setattr(shortcuts.sys, "platform", "darwin")
    monkeypatch.setattr(shortcuts.shutil, "which", lambda name: None)
    calls = []
    def fake_run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "Local GitHub PR workspaces")
    monkeypatch.setattr(shortcuts.subprocess, "run", fake_run)
    output = tmp_path / "scripts"
    shortcuts.prepare(pr, output, scripts_only=True)
    assert len(list(output.glob("*.applescript"))) == 4
    assert not list(output.glob("*.shortcut"))
    assert calls == [[str(pr), "--help"]]


@pytest.mark.skipif(not shutil.which("osacompile"), reason="macOS AppleScript compiler required")
def test_scripts_compile_without_running(tmp_path):
    sources = list(SCRIPT.parent.glob("*.applescript"))
    assert len(sources) == 4
    for index, arguments in enumerate(shortcuts.ACTIONS.values()):
        source = tmp_path / f"{index}.applescript"
        source.write_text(shortcuts.applescript(Path('/a path/with"quotes/and\'apostrophes/pr'), arguments))
        sources.append(source)
    for index, source in enumerate(sources):
        result = subprocess.run(
            ["osacompile", "-o", str(tmp_path / f"{index}.scpt"), str(source)],
            capture_output=True, text=True, timeout=30,
        )
        assert result.returncode == 0, result.stderr


def test_committed_scripts_match_actions_and_keep_cleanup_interactive():
    names = {
        "open-vscode.applescript": shortcuts.ACTIONS["PR - VS Code"],
        "open-intellij.applescript": shortcuts.ACTIONS["PR - IntelliJ"],
        "open-opencode.applescript": shortcuts.ACTIONS["PR - OpenCode"],
        "clean-all.applescript": shortcuts.ACTIONS["PR - Clean All"],
    }
    for filename, arguments in names.items():
        script = (SCRIPT.parent / filename).read_text()
        assert " ".join(arguments) in script
        assert '$HOME/.local/bin/pr' in script
        assert 'tell application "Terminal"' in script
        assert "DELETE" not in script and "yes" not in script
