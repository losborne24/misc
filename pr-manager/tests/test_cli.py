from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from pr_manager import cli, ide
from pr_manager.errors import ManagerError
from pr_manager.git import Git, require_command
from pr_manager.github import PullRequest
from pr_manager.workspace import registry


@pytest.fixture(autouse=True)
def fake_github(monkeypatch):
    monkeypatch.setattr("pr_manager.ide.focus_pr_view", lambda *args: None)
    monkeypatch.setattr("pr_manager.cli.require_command", lambda name: None)
    monkeypatch.setattr("pr_manager.github.metadata", lambda repo, number:
                        PullRequest(number, "PR title", "OPEN", "feature", "main"))


def invoke(env, *args):
    return cli.main(["--config", str(env.config_path), *args])


@pytest.mark.parametrize("name", ["vscode", "intellij", "opencode"])
def test_open_cli_and_shared_workspace(env, monkeypatch, name):
    launches = []
    monkeypatch.setattr("pr_manager.ide.launch", lambda config, ide_name, path: launches.append((ide_name, path)))
    assert invoke(env, "open", "https://github.com/org/ui/pull/12", "--ide", name) == 0
    assert invoke(env, "open", "12", "--repo", "UI") == 0
    assert launches == [(name, env.config.workspace_root / "UI/12"),
                        ("vscode", env.config.workspace_root / "UI/12")]
    assert len(Git(env.repo).worktrees()) == 2


@pytest.mark.parametrize("state", ["OPEN", "MERGED", "CLOSED"])
def test_list(env, monkeypatch, capsys, state):
    path = env.open()
    (path / "new.txt").write_text("local")
    monkeypatch.setattr("pr_manager.github.metadata", lambda repo, number:
                        PullRequest(number, "Updated PR title", state, "feature", "main"))
    assert invoke(env, "list") == 0
    output = capsys.readouterr().out
    assert all(value in output for value in ["UI", "12", "Updated PR title", str(path), "MODIFIED", state])


def test_list_github_failure_is_visible(env, monkeypatch, capsys):
    env.open()
    def fail(*args):
        raise ManagerError("GitHub unavailable")
    monkeypatch.setattr("pr_manager.github.metadata", fail)
    assert invoke(env, "list") == 1
    output = capsys.readouterr()
    assert "GitHub unavailable" in output.err
    assert "UNKNOWN (cached: OPEN)" in output.out
    assert "A PR" in output.out


def test_dry_run_does_not_modify_registry_or_git(env, capsys):
    path = env.open()
    before = (env.config.workspace_root / ".pr-manager.json").read_bytes()
    assert invoke(env, "clean", "--dry-run") == 0
    assert "Dry run: 1" in capsys.readouterr().out
    assert path.exists()
    assert Git(env.repo).ref_exists("refs/pr/12")
    assert (env.config.workspace_root / ".pr-manager.json").read_bytes() == before


def test_empty_dry_run_creates_nothing(env):
    assert invoke(env, "clean", "--dry-run") == 0
    assert not env.config.workspace_root.exists()


def test_clean_all_multiple_repositories(env, monkeypatch):
    other = env.repo.parent / "another clone"
    from pr_manager.git import run
    run(["git", "clone", "-q", str(env.source), str(other)])
    data = yaml.safe_load(env.config_path.read_text())
    data["repositories"]["Backend"] = {"path": str(other), "github": "org/backend"}
    env.config_path.write_text(yaml.safe_dump(data))
    assert invoke(env, "open", "1", "--repo", "Backend") == 0
    first = env.open()
    second = env.open(number=13)
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--all") == 0
    assert not first.exists() and not second.exists()
    assert not (env.config.workspace_root / "Backend/1").exists()
    assert env.repo.exists() and other.exists()
    with registry(env.config) as store:
        assert not store.entries


def test_clean_filtered_repository(env, monkeypatch):
    other = env.repo.parent / "another clone"
    from pr_manager.git import run
    run(["git", "clone", "-q", str(env.source), str(other)])
    data = yaml.safe_load(env.config_path.read_text())
    data["repositories"]["Backend"] = {"path": str(other), "github": "org/backend"}
    env.config_path.write_text(yaml.safe_dump(data))
    assert invoke(env, "open", "1", "--repo", "Backend") == 0
    path = env.open()
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--repo", "UI") == 0
    assert not path.exists()
    assert (env.config.workspace_root / "Backend/1").exists()


@pytest.mark.parametrize("kind", ["dirty", "ignored", "commit"])
def test_clean_two_confirmations(env, monkeypatch, kind):
    path = env.open()
    filename = "ignored.txt" if kind == "ignored" else "local.txt"
    (path / filename).write_text("valuable")
    if kind == "commit":
        Git(path).call("add", filename)
        Git(path).call("commit", "-qm", "Local")
    prompts = []
    def cancel_second(prompt, expected):
        prompts.append(expected)
        return expected == "yes"
    monkeypatch.setattr(cli, "_confirm", cancel_second)
    assert invoke(env, "clean", "--all") == 0
    assert prompts == ["yes", "DELETE"]
    assert path.exists()
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--all") == 0
    assert not path.exists()


def test_cancel_clean(env, monkeypatch):
    path = env.open()
    monkeypatch.setattr(cli, "_confirm", lambda *args: False)
    assert invoke(env, "clean", "--all") == 0
    assert path.exists()


def test_noninteractive_cleanup_refused(env, monkeypatch, capsys):
    path = env.open()
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert invoke(env, "clean", "--all") == 1
    assert "interactive terminal" in capsys.readouterr().err
    assert path.exists()


def test_new_changes_after_preview_are_protected(env, monkeypatch, capsys):
    path = env.open()
    def mutate(prompt, expected):
        (path / "just-created.txt").write_text("new data")
        return True
    monkeypatch.setattr(cli, "_confirm", mutate)
    assert invoke(env, "clean", "--all") == 1
    assert "explicit DELETE" in capsys.readouterr().err
    assert path.exists()


def test_clean_individual_failure_continues(env, monkeypatch, capsys):
    first = env.open()
    second = env.open(number=13)
    original = Git.call
    def fail_one(self, *args):
        if args[:2] == ("worktree", "remove") and str(first) in args:
            raise ManagerError("simulated Git failure")
        return original(self, *args)
    monkeypatch.setattr(Git, "call", fail_one)
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--all") == 1
    assert "FAILED UI#12" in capsys.readouterr().err
    assert first.exists() and not second.exists()
    with registry(env.config) as store:
        assert [e.number for e in store.entries] == [12]


def test_locked_workspace_skipped_while_others_removed(env, monkeypatch, capsys):
    first = env.open()
    second = env.open(number=13)
    Git(env.repo).call("worktree", "lock", str(first))
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--all") == 1
    assert "SKIP UI#12" in capsys.readouterr().err
    assert first.exists() and not second.exists()


def test_clean_missing_directory(env, monkeypatch):
    import shutil
    path = env.open()
    shutil.rmtree(path)
    monkeypatch.setattr(cli, "_confirm", lambda *args: True)
    assert invoke(env, "clean", "--all") == 0
    assert not Git(env.repo).ref_exists("refs/heads/pr/12")
    assert len(Git(env.repo).worktrees()) == 1


def test_clean_requires_scope(env, capsys):
    assert invoke(env, "clean") == 1
    assert "Choose clean --all" in capsys.readouterr().err


def test_browser_open(env, monkeypatch):
    monkeypatch.setattr(cli, "browser_url", lambda: "https://github.com/org/ui/pull/12/files")
    assert invoke(env, "open", "--browser") == 0
    assert invoke(env, "open", "12", "--browser", "--repo", "UI") == 1


def test_browser_applescript(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    calls = []
    monkeypatch.setattr(cli, "run", lambda args: calls.append(args) or "https://github.com/org/ui/pull/12")
    assert cli.browser_url().endswith("/12")
    assert calls[0][:2] == ["osascript", "-e"]
    assert "Google Chrome" in calls[0][2]
    monkeypatch.setattr(sys, "platform", "linux")
    with pytest.raises(ManagerError, match="macOS"):
        cli.browser_url()


@pytest.mark.parametrize("name", ["vscode", "intellij", "opencode"])
def test_ide_launch_arguments_and_cwd(env, monkeypatch, name):
    path = Path("/a workspace with spaces/12")
    calls = []
    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr("pr_manager.ide.subprocess.run", fake_run)
    ide.launch(env.config, name, path)
    assert calls == [(["true"] if name == "opencode" else ["true", str(path)], {"cwd": path})]


def test_missing_launcher_creates_no_workspace(env, monkeypatch, capsys):
    monkeypatch.setattr("pr_manager.git.shutil.which", lambda name: None)
    assert invoke(env, "open", "12", "--repo", "UI") == 1
    assert "not found" in capsys.readouterr().err
    assert not env.config.workspace_root.exists()


def test_ide_failure_leaves_workspace(env, monkeypatch):
    monkeypatch.setattr("pr_manager.ide.launch", lambda *args:
                        (_ for _ in ()).throw(ManagerError("launcher failed")))
    assert invoke(env, "open", "12", "--repo", "UI") == 1
    assert (env.config.workspace_root / "UI/12").exists()


def test_missing_required_command(monkeypatch):
    monkeypatch.setattr("pr_manager.git.shutil.which", lambda name: None)
    with pytest.raises(ManagerError, match="Install it or fix PATH"):
        require_command("gh")
