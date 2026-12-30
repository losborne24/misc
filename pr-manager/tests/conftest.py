from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

from pr_manager.config import load_config
from pr_manager.git import Git, run
from pr_manager.github import PullRequest
from pr_manager.workspace import Workspaces, registry


@dataclass
class Environment:
    config_path: Path
    source: Path
    repo: Path

    @property
    def config(self):
        return load_config(self.config_path)

    def commit(self, name="change.txt", contents="new\n"):
        (self.source / name).write_text(contents)
        Git(self.source).call("add", "--", name)
        Git(self.source).call("commit", "-qm", f"Change {name}")
        return Git(self.source).call("rev-parse", "HEAD")

    def open(self, number=12, state="OPEN"):
        config = self.config
        with registry(config, write=True) as store:
            return Workspaces(config, store).open(
                config.repository("UI"), PullRequest(number, "A PR", state, "feature", "main"),
            )


@pytest.fixture
def env(tmp_path, monkeypatch):
    # Do not inherit the user's hooks, identity, signing, excludes, or Git config.
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    global_config = tmp_path / "gitconfig"
    global_config.write_text(
        "[user]\n name = Test\n email = test@example.invalid\n"
        "[commit]\n gpgsign = false\n[core]\n hooksPath = /dev/null\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(global_config))
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        monkeypatch.delenv(name, raising=False)
    source = (tmp_path / "source").resolve()
    repo = (tmp_path / "primary clone").resolve()
    source.mkdir()
    run(["git", "init", "-q", "-b", "main", str(source)])
    (source / "tracked.txt").write_text("original\n")
    (source / ".gitignore").write_text("ignored.txt\n")
    Git(source).call("add", ".")
    Git(source).call("commit", "-qm", "Initial")
    run(["git", "clone", "-q", str(source), str(repo)])
    config_path = tmp_path / "config.yaml"
    config_path.write_text(yaml.safe_dump({
        "workspace_root": str(tmp_path / "work spaces"),
        "repositories": {"UI": {"path": str(repo), "github": "org/ui"}},
        "ides": {"vscode": "true", "intellij": "true", "opencode": "true"},
    }))

    def local_fetch(self, github, number, ref):
        self.call("fetch", "--no-tags", str(source), f"+refs/heads/main:{ref}")

    monkeypatch.setattr(Git, "fetch", local_fetch)
    return Environment(config_path, source, repo)
