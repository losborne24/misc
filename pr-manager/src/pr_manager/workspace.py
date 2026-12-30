"""Registry-backed ownership and conservative worktree lifecycle operations."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
import json
import os
from pathlib import Path
import tempfile
from typing import Callable

from .config import Config, Repository
from .errors import ManagerError
from .git import Git
from .github import PullRequest


@dataclass
class Entry:
    repository: str
    github: str
    repo_path: str
    number: int
    path: str
    title: str
    state: str
    head: str
    base: str

    @property
    def branch(self) -> str:
        return f"pr/{self.number}"

    @property
    def ref(self) -> str:
        return f"refs/pr/{self.number}"


class Registry:
    def __init__(self, config: Config):
        self.config = config
        self.path = config.workspace_root / ".pr-manager.json"
        self.entries: list[Entry] = []

    def load(self) -> None:
        if self.path.is_symlink():
            raise ManagerError(f"Refusing symlinked registry: {self.path}")
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            if data["version"] != 1 or not isinstance(data["workspaces"], list):
                raise ValueError("unsupported registry format")
            self.entries = [Entry(**item) for item in data["workspaces"]]
            seen = set()
            for entry in self.entries:
                if type(entry.number) is not int or entry.number <= 0:
                    raise ValueError("invalid PR number")
                if not all(isinstance(v, str) for k, v in asdict(entry).items() if k != "number"):
                    raise ValueError("invalid workspace fields")
                key = (entry.repository, entry.number)
                if key in seen:
                    raise ValueError("duplicate workspace")
                seen.add(key)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise ManagerError(f"Cannot read registry {self.path}: {exc}. No workspaces were changed.") from exc

    def save(self) -> None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False) as file:
                temporary = Path(file.name)
                json.dump({"version": 1, "workspaces": [asdict(e) for e in self.entries]}, file, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()

    def find(self, repo: Repository, number: int) -> Entry | None:
        return next((e for e in self.entries if e.repository == repo.name and e.number == number), None)


@contextmanager
def registry(config: Config, *, write: bool = False):
    """Lock the root directory itself; read/dry-run need not create any files."""
    root = config.workspace_root
    if write:
        root.mkdir(parents=True, exist_ok=True)
    store = Registry(config)
    if not root.exists():
        yield store
        return
    descriptor = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ManagerError("Another pr command is using this workspace root. Try again shortly.") from None
        store.load()
        yield store
    finally:
        os.close(descriptor)


@dataclass
class Inspection:
    exists: bool
    registered: bool
    dirty: bool = False
    ignored: bool = False
    branch_matches: bool = True
    local_commits: int = 0
    locked: bool = False


class Workspaces:
    def __init__(self, config: Config, store: Registry, report: Callable[[str], None] = print):
        self.config = config
        self.store = store
        self.report = report

    def validate(self, entry: Entry) -> tuple[Repository, Path, Git]:
        repo = self.config.repository(entry.repository)
        expected = self.config.workspace_root / repo.name / str(entry.number)
        if entry.path != str(expected) or entry.repo_path != str(repo.path) or entry.github != repo.github:
            raise ManagerError(f"Configuration/registry mismatch for {entry.repository}#{entry.number}; restore the original mapping.")
        if expected.is_symlink() or expected.resolve() != expected:
            raise ManagerError(f"Refusing symlinked or out-of-root workspace: {expected}")
        git = Git(repo.path)
        git.validate_primary()
        # Protect all configured clones, including ones added after registration.
        for primary in self.config.repositories.values():
            if expected == primary.path or expected in primary.path.parents or primary.path in expected.parents:
                raise ManagerError(f"Refusing workspace overlapping a primary clone: {expected}")
        return repo, expected, git

    def inspect(self, entry: Entry) -> Inspection:
        _, path, git = self.validate(entry)
        trees = git.worktrees()
        tree = next((t for t in trees if Path(t["worktree"]) == path), None)
        result = Inspection(path.exists(), tree is not None)
        stale_backpointer = None
        if tree:
            if "bare" in tree or trees[0] == tree:
                raise ManagerError(f"Refusing primary/bare worktree: {path}")
            result.branch_matches = tree.get("branch") == f"refs/heads/{entry.branch}"
            result.locked = "locked" in tree
        if path.exists():
            if not path.is_dir() or not (path / ".git").is_file() or (path / ".git").is_symlink():
                raise ManagerError(f"Workspace is not a linked Git worktree; leaving it untouched: {path}")
            local = Git(path)
            common_dir = git.common_dir()
            if local.common_dir() != common_dir:
                raise ManagerError(f"Workspace belongs to a different repository: {path}")
            gitdir = Path(local.call("rev-parse", "--absolute-git-dir")).resolve()
            if gitdir.parent != common_dir / "worktrees":
                raise ManagerError(f"Workspace does not have a linked-worktree Git directory: {path}")
            if Path(local.call("rev-parse", "--show-toplevel")).resolve() != path:
                raise ManagerError(f"Workspace Git root does not match: {path}")
            result.branch_matches = local.call("rev-parse", "--symbolic-full-name", "HEAD") == f"refs/heads/{entry.branch}"
            result.dirty = local.dirty()
            result.ignored = local.ignored()
            backpointer = gitdir / "gitdir"
            if backpointer.is_file():
                stale_backpointer = Path(backpointer.read_text().strip()).parent
        for other in trees:
            if Path(other["worktree"]) != path and other.get("branch") == f"refs/heads/{entry.branch}":
                if Path(other["worktree"]) == stale_backpointer and not stale_backpointer.exists() and "locked" not in other:
                    continue  # Our own stale registration can be repaired in place.
                raise ManagerError(f"Managed branch {entry.branch} is in use elsewhere: {other['worktree']}")
        if git.ref_exists(f"refs/heads/{entry.branch}"):
            result.local_commits = (
                int(git.call("rev-list", "--count", f"{entry.ref}..refs/heads/{entry.branch}"))
                if git.ref_exists(entry.ref) else -1
            )
        return result

    def _bind_pr(self, entry: Entry, git: Git) -> None:
        # This is the GitHub Pull Requests extension's native branch metadata.
        # Only our dedicated branch is configured; files and upstreams are untouched.
        try:
            git.call(
                "config", "--local", "--replace-all",
                f"branch.{entry.branch}.github-pr-owner-number",
                f"{entry.github.replace('/', '#')}#{entry.number}",
            )
        except ManagerError as exc:
            self.report(f"Warning: could not bind {entry.branch} to its GitHub PR: {exc}")

    def open(self, repo: Repository, pr: PullRequest) -> Path:
        entry = self.store.find(repo, pr.number)
        if entry is None:
            path = self.config.workspace_root / repo.name / str(pr.number)
            entry = Entry(repo.name, repo.github, str(repo.path), pr.number, str(path),
                          pr.title, pr.state, pr.head, pr.base)
            _, path, git = self.validate(entry)
            if path.exists() or any(Path(t["worktree"]) == path for t in git.worktrees()):
                raise ManagerError(f"Unmanaged path/worktree already exists: {path}. Nothing was adopted or overwritten.")
            if git.ref_exists(f"refs/heads/{entry.branch}") or git.ref_exists(entry.ref):
                raise ManagerError(f"Branch {entry.branch} or reference {entry.ref} already exists; refusing to take ownership.")
            # Persist intent before touching Git. If interrupted, subsequent commands
            # can safely retry or clean just these reserved resources.
            self.store.entries.append(entry)
            self.store.save()
        repo, path, git = self.validate(entry)
        status = self.inspect(entry)
        entry.title, entry.state, entry.head, entry.base = pr.title, pr.state, pr.head, pr.base
        self.store.save()
        self.report(f"{repo.name}#{pr.number}: {pr.title} [{pr.state}] ({pr.head} -> {pr.base})")
        if status.exists:
            if status.branch_matches and not status.locked:
                self._bind_pr(entry, git)
            if status.dirty or not status.branch_matches or status.locked:
                reason = "uncommitted changes" if status.dirty else "a different branch or a worktree lock"
                self.report(f"Preserving existing workspace ({reason}); no fetch/update performed.")
                return path
            if not status.registered:
                git.call("worktree", "repair", str(path))
            try:
                git.fetch(repo.github, pr.number, entry.ref)
                Git(path).call("merge", "--ff-only", "--no-overwrite-ignore", entry.ref)
            except ManagerError as exc:
                # Reuse still works offline, after a force-push, or with local commits.
                self.report(f"Warning: workspace preserved without updating: {exc}")
            return path
        if status.locked or not status.branch_matches:
            raise ManagerError(f"Stale registration is locked or uses another branch: {path}")
        if status.registered:
            # The path is absent; no files can be discarded. Do not prune other
            # worktrees' registrations to recover this one.
            git.call("worktree", "remove", "--force", str(path))
        git.fetch(repo.github, pr.number, entry.ref)
        path.parent.mkdir(parents=True, exist_ok=True)
        if git.ref_exists(f"refs/heads/{entry.branch}"):
            git.call("worktree", "add", str(path), entry.branch)
            try:
                Git(path).call("merge", "--ff-only", "--no-overwrite-ignore", entry.ref)
            except ManagerError as exc:
                self.report(f"Warning: recovered branch preserved without updating: {exc}")
        else:
            git.call("worktree", "add", "-b", entry.branch, str(path), entry.ref)
        self._bind_pr(entry, git)
        return path

    def remove(self, entry: Entry, *, allow_data_loss: bool = False) -> None:
        _, path, git = self.validate(entry)
        status = self.inspect(entry)  # Recheck immediately before removal.
        if not status.branch_matches or status.locked:
            raise ManagerError(f"Refusing locked workspace or workspace on another branch: {path}")
        if (status.dirty or status.ignored or status.local_commits) and not allow_data_loss:
            raise ManagerError(f"Workspace contains local data; explicit DELETE confirmation is required: {path}")
        if status.exists and not status.registered:
            git.call("worktree", "repair", str(path))
            if not self.inspect(entry).registered:
                raise ManagerError(f"Could not repair worktree registration: {path}")
        if status.exists or status.registered:
            args = ["worktree", "remove"]
            if not status.exists or status.dirty or status.ignored:
                args.append("--force")
            git.call(*args, str(path))
        if git.ref_exists(f"refs/heads/{entry.branch}"):
            git.call("branch", "-D", entry.branch)
        if git.ref_exists(entry.ref):
            git.call("update-ref", "-d", entry.ref)
        # worktree remove already removes our registration; no global prune is
        # necessary (and it could affect unrelated stale worktrees).
        self.store.entries.remove(entry)
        self.store.save()
