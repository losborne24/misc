import json

import pytest
import yaml

from pr_manager.config import load_config
from pr_manager.errors import ManagerError
from pr_manager.github import metadata, parse_pr_url, resolve_pr


@pytest.mark.parametrize("suffix", ["", "/", "/files", "/commits", "/checks", "?a=b#discussion"])
def test_pr_url(suffix):
    assert parse_pr_url(f"https://github.com/org/repo/pull/123{suffix}") == ("org/repo", 123)


@pytest.mark.parametrize("url", [
    "https://evil.com/org/repo/pull/1", "http://github.com/org/repo/pull/1",
    "https://github.com.evil/org/repo/pull/1", "https://github.com/org/repo/pull/0",
    "https://github.com/org/repo/issues/1", "https://github.com/org/repo/pull/../1",
    "https://github.com/user@github.com/org/repo/pull/1", "1",
    "https://[invalid",
])
def test_bad_url(url):
    with pytest.raises(ManagerError):
        parse_pr_url(url)


def test_resolve(env):
    config = env.config
    repo, number = resolve_pr(config, "https://github.com/ORG/UI/pull/12", None)
    assert (repo.name, number) == ("UI", 12)
    assert resolve_pr(config, "12", "UI") == (repo, 12)
    with pytest.raises(ManagerError, match="requires --repo"):
        resolve_pr(config, "12", None)
    with pytest.raises(ManagerError, match="not configured"):
        resolve_pr(config, "12", "unknown")
    with pytest.raises(ManagerError, match="conflicts"):
        resolve_pr(config, "https://github.com/org/ui/pull/12", "other")
    with pytest.raises(ManagerError, match="mapping"):
        resolve_pr(config, "https://github.com/org/unknown/pull/12", None)


def test_relative_paths_and_command_arguments(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("""
workspace_root: workspaces
repositories:
  UI:
    path: projects/ui
    github: org/ui
ides:
  vscode: 'code --new-window'
  intellij: [idea, --wait]
""")
    config = load_config(path)
    assert config.workspace_root == tmp_path / "workspaces"
    assert config.repository("UI").path == tmp_path / "projects/ui"
    assert config.ides["vscode"] == ["code", "--new-window"]
    assert config.ides["intellij"] == ["idea", "--wait"]


@pytest.mark.parametrize("change", [
    {"workspace_root": None}, {"repositories": {}}, {"ides": []},
    {"repositories": {"../escape": {"path": "clone", "github": "org/ui"}}},
    {"ides": {"vscode": ""}}, {"repositories": {"UI": {"path": "clone", "github": "bad"}}},
])
def test_invalid_config(tmp_path, change):
    value = {"workspace_root": "work", "repositories": {"UI": {"path": "clone", "github": "org/ui"}}}
    value.update(change)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(value))
    with pytest.raises(ManagerError):
        load_config(path)


def test_primary_overlap(env):
    data = yaml.safe_load(env.config_path.read_text())
    data["workspace_root"] = str(env.repo / "nested")
    env.config_path.write_text(yaml.safe_dump(data))
    with pytest.raises(ManagerError, match="overlap"):
        env.config


@pytest.mark.parametrize("state", ["OPEN", "MERGED", "CLOSED"])
def test_metadata(env, monkeypatch, state):
    def fake_run(args):
        assert args[:4] == ["gh", "pr", "view", "12"]
        assert args[4:6] == ["--repo", "org/ui"]
        return json.dumps({"number": 12, "title": "PR", "state": state,
                           "headRefName": "fork-feature", "baseRefName": "main"})
    monkeypatch.setattr("pr_manager.github.run", fake_run)
    assert metadata(env.config.repository("UI"), 12).state == state


def test_gh_errors(env, monkeypatch):
    def fail(args):
        raise ManagerError("gh authentication failed; run gh auth login")
    monkeypatch.setattr("pr_manager.github.run", fail)
    with pytest.raises(ManagerError, match="authentication"):
        metadata(env.config.repository("UI"), 12)
    monkeypatch.setattr("pr_manager.github.run", lambda args: "{}")
    with pytest.raises(ManagerError, match="Invalid GitHub"):
        metadata(env.config.repository("UI"), 12)
