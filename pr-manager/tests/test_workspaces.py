import json
import shutil

import pytest

from pr_manager.errors import ManagerError
from pr_manager.git import Git, run
from pr_manager.workspace import Workspaces, registry


def test_create_reuse_and_fast_forward(env):
    primary_before = Git(env.repo).call("rev-parse", "HEAD")
    path = env.open()
    assert path == env.config.workspace_root / "UI" / "12"
    assert Git(path).call("branch", "--show-current") == "pr/12"
    assert Git(env.repo).ref_exists("refs/pr/12")
    tip = env.commit()
    assert env.open() == path
    assert Git(path).call("rev-parse", "HEAD") == tip
    assert Git(env.repo).call("rev-parse", "HEAD") == primary_before
    assert Git(env.repo).call("branch", "--show-current") == "main"
    assert len(Git(env.repo).worktrees()) == 2


def test_open_binds_managed_branch_to_github_pr(env):
    primary_before = Git(env.repo).call("rev-parse", "HEAD")
    path = env.open()
    assert Git(path).call("config", "--local", "--get-all", "branch.pr/12.github-pr-owner-number") == "org#ui#12"
    assert Git(env.repo).call("branch", "--show-current") == "main"
    assert Git(env.repo).call("rev-parse", "HEAD") == primary_before


@pytest.mark.parametrize("dirty", [False, True])
def test_reopen_refreshes_pr_binding_without_losing_changes(env, dirty):
    path = env.open()
    key = "branch.pr/12.github-pr-owner-number"
    Git(path).call("config", "--local", "--replace-all", key, "wrong#repo#99")
    Git(path).call("config", "--local", "--add", key, "another#repo#98")
    if dirty:
        (path / "tracked.txt").write_text("valuable local changes")
        Git(path).call("add", "tracked.txt")
        (path / "untracked.txt").write_text("untracked local changes")
    before = Git(path).call("status", "--porcelain")
    assert env.open() == path
    assert Git(path).call("config", "--local", "--get-all", key) == "org#ui#12"
    assert Git(path).call("status", "--porcelain") == before
    if dirty:
        assert (path / "tracked.txt").read_text() == "valuable local changes"
        assert (path / "untracked.txt").read_text() == "untracked local changes"


@pytest.mark.parametrize("state", ["switched", "detached", "locked"])
def test_binding_skips_switched_detached_or_locked_workspaces(env, state):
    path = env.open()
    key = "branch.pr/12.github-pr-owner-number"
    Git(path).call("config", "--local", "--replace-all", key, "existing#metadata#99")
    if state == "switched":
        Git(path).call("checkout", "-b", "user-branch")
        Git(path).call("config", "--local", "branch.user-branch.github-pr-owner-number", "user#pr#1")
    elif state == "detached":
        Git(path).call("checkout", "--detach")
    else:
        Git(env.repo).call("worktree", "lock", str(path))
    assert env.open() == path
    assert Git(path).call("config", "--local", "--get-all", key) == "existing#metadata#99"
    if state == "switched":
        assert Git(path).call("config", "--local", "--get", "branch.user-branch.github-pr-owner-number") == "user#pr#1"


def test_binding_failure_warns_but_preserves_open(env, monkeypatch, capsys):
    original = Git.call
    def fail_config(self, *args):
        if args[:3] == ("config", "--local", "--replace-all"):
            raise ManagerError("Git config is locked")
        return original(self, *args)
    monkeypatch.setattr(Git, "call", fail_config)
    assert env.open().exists()
    output = capsys.readouterr().out
    assert "Warning:" in output and "Git config is locked" in output


@pytest.mark.parametrize("kind", ["modified", "staged", "untracked", "deleted"])
def test_preserve_local_changes(env, kind):
    path = env.open()
    before = Git(path).call("rev-parse", "HEAD")
    if kind == "untracked":
        (path / "untracked.txt").write_text("valuable")
    elif kind == "deleted":
        (path / "tracked.txt").unlink()
    else:
        (path / "tracked.txt").write_text("valuable")
        if kind == "staged":
            Git(path).call("add", "tracked.txt")
    status = Git(path).call("status", "--porcelain")
    env.commit("tracked.txt", "upstream")
    assert env.open() == path
    assert Git(path).call("rev-parse", "HEAD") == before
    assert Git(path).call("status", "--porcelain") == status
    if kind not in ("untracked", "deleted"):
        assert (path / "tracked.txt").read_text() == "valuable"


def test_divergent_local_commit_preserved(env):
    path = env.open()
    (path / "local.txt").write_text("local")
    Git(path).call("add", "local.txt")
    Git(path).call("commit", "-qm", "Local")
    before = Git(path).call("rev-parse", "HEAD")
    env.commit("upstream.txt")
    assert env.open() == path
    assert Git(path).call("rev-parse", "HEAD") == before
    assert (path / "local.txt").read_text() == "local"


def test_upstream_force_push_does_not_reset(env):
    env.commit()
    path = env.open()
    before = Git(path).call("rev-parse", "HEAD")
    # Simulate a rewritten source without resetting any user's repository.
    Git(env.source).call("checkout", "--orphan", "rewritten")
    env.commit("rewritten.txt")
    Git(env.source).call("branch", "-f", "main", "HEAD")
    env.open()
    assert Git(path).call("rev-parse", "HEAD") == before


def test_ignored_file_not_overwritten_by_update(env):
    path = env.open()
    (path / "ignored.txt").write_text("valuable ignored content")
    (env.source / "ignored.txt").write_text("upstream")
    Git(env.source).call("add", "-f", "ignored.txt")
    Git(env.source).call("commit", "-qm", "Track previously ignored file")
    env.open()
    assert (path / "ignored.txt").read_text() == "valuable ignored content"


@pytest.mark.parametrize("state", ["MERGED", "CLOSED"])
def test_open_closed_or_merged(env, state):
    path = env.open(state=state)
    assert path.exists()
    with registry(env.config) as store:
        assert store.entries[0].state == state


def test_recreate_missing_directory_preserves_branch(env):
    path = env.open()
    shutil.rmtree(path)  # Only this test's temporary worktree.
    tip = env.commit()
    assert env.open() == path
    assert Git(path).call("rev-parse", "HEAD") == tip


def test_repair_stale_gitdir(env):
    path = env.open()
    git_file = path / ".git"
    original = git_file.read_text()
    gitdir = original.strip().removeprefix("gitdir: ")
    # A stale back-pointer is precisely what git worktree repair fixes.
    from pathlib import Path
    (Path(gitdir) / "gitdir").write_text(str(path.parent / "old-location/.git"))
    assert env.open() == path
    assert Git(path).call("status", "--porcelain") == ""


def test_unmanaged_path_and_branch_are_not_adopted(env):
    path = env.config.workspace_root / "UI" / "12"
    path.mkdir(parents=True)
    (path / "valuable").write_text("keep")
    with pytest.raises(ManagerError, match="Unmanaged"):
        env.open()
    assert (path / "valuable").read_text() == "keep"
    Git(env.repo).call("branch", "pr/13")
    with pytest.raises(ManagerError, match="ownership"):
        env.open(number=13)


@pytest.mark.parametrize("detached", [False, True])
def test_switched_branch_reused_but_not_removed(env, detached):
    path = env.open()
    if detached:
        Git(path).call("checkout", "--detach")
    else:
        Git(path).call("checkout", "-b", "my-own-branch")
    assert env.open() == path
    with registry(env.config) as store:
        with pytest.raises(ManagerError, match="another branch"):
            Workspaces(env.config, store).remove(store.entries[0], allow_data_loss=True)
    assert path.exists()


def test_clean_removes_only_owned_resources(env, tmp_path):
    path = env.open()
    unrelated = tmp_path / "unrelated"
    Git(env.repo).call("worktree", "add", "-b", "unrelated", str(unrelated))
    with registry(env.config) as store:
        Workspaces(env.config, store).remove(store.entries[0])
        assert store.entries == []
    assert not path.exists()
    assert not Git(env.repo).ref_exists("refs/heads/pr/12")
    assert not Git(env.repo).ref_exists("refs/pr/12")
    with pytest.raises(ManagerError):
        Git(env.repo).call("config", "--local", "--get", "branch.pr/12.github-pr-owner-number")
    assert unrelated.exists() and env.repo.exists()
    assert Git(env.repo).ref_exists("refs/heads/unrelated")


@pytest.mark.parametrize("kind", ["dirty", "ignored", "local_commits"])
def test_clean_local_data_requires_permission(env, kind):
    path = env.open()
    name = "ignored.txt" if kind == "ignored" else "local.txt"
    (path / name).write_text("valuable")
    if kind == "local_commits":
        Git(path).call("add", name)
        Git(path).call("commit", "-qm", "Local commit")
    with registry(env.config) as store:
        manager = Workspaces(env.config, store)
        with pytest.raises(ManagerError, match="explicit DELETE"):
            manager.remove(store.entries[0])
        assert path.exists()
        manager.remove(store.entries[0], allow_data_loss=True)
    assert not path.exists()


def test_locked_worktree_protected(env):
    path = env.open()
    Git(env.repo).call("worktree", "lock", str(path))
    assert env.open() == path
    with registry(env.config) as store:
        with pytest.raises(ManagerError, match="locked"):
            Workspaces(env.config, store).remove(store.entries[0], allow_data_loss=True)
    assert path.exists()


def test_symlink_escape_protected(env, tmp_path):
    path = env.open()
    moved = tmp_path / "outside"
    path.rename(moved)
    path.symlink_to(moved, target_is_directory=True)
    with registry(env.config) as store:
        with pytest.raises(ManagerError, match="symlinked"):
            Workspaces(env.config, store).remove(store.entries[0], allow_data_loss=True)
    assert moved.exists()


def test_forged_primary_path_protected(env):
    env.open()
    with registry(env.config) as store:
        store.entries[0].path = str(env.repo)
        with pytest.raises(ManagerError, match="mismatch"):
            Workspaces(env.config, store).remove(store.entries[0], allow_data_loss=True)
    assert env.repo.exists()


def test_workspace_replaced_by_other_repository_is_protected(env, tmp_path):
    path = env.open()
    Git(env.repo).call("worktree", "remove", str(path))
    run(["git", "clone", "-q", str(env.source), str(path)])
    with registry(env.config) as store:
        with pytest.raises(ManagerError, match="linked Git worktree"):
            Workspaces(env.config, store).remove(store.entries[0], allow_data_loss=True)
    assert path.exists()


def test_corrupt_registry_fails_closed(env):
    env.open()
    registry_path = env.config.workspace_root / ".pr-manager.json"
    registry_path.write_text("{bad")
    with pytest.raises(ManagerError, match="No workspaces were changed"):
        with registry(env.config):
            pass


def test_registry_rejects_invalid_number(env):
    env.open()
    registry_path = env.config.workspace_root / ".pr-manager.json"
    value = json.loads(registry_path.read_text())
    value["workspaces"][0]["number"] = "../escape"
    registry_path.write_text(json.dumps(value))
    with pytest.raises(ManagerError, match="invalid PR number"):
        with registry(env.config):
            pass


def test_fetch_failure_is_actionable_and_retryable(env, monkeypatch):
    original = Git.fetch
    def fail(*args):
        raise ManagerError("Git fetch failed: authentication")
    monkeypatch.setattr(Git, "fetch", fail)
    with pytest.raises(ManagerError, match="authentication"):
        env.open()
    with registry(env.config) as store:
        assert len(store.entries) == 1
    monkeypatch.setattr(Git, "fetch", original)
    assert env.open().exists()


def test_git_error(env):
    with pytest.raises(ManagerError, match="failed"):
        Git(env.repo).call("not-a-command")


def test_parallel_command_is_rejected(env):
    with registry(env.config, write=True):
        with pytest.raises(ManagerError, match="Another pr command"):
            with registry(env.config):
                pass
