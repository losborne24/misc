"""Small, shell-free Git operations. No repository configuration is changed."""

from pathlib import Path
import shutil
import subprocess

from .errors import ManagerError


def require_command(command: str) -> None:
    if not shutil.which(command):
        raise ManagerError(f"Required command {command!r} not found. Install it or fix PATH.")


def run(args: list[str], cwd: Path | None = None) -> str:
    try:
        result = subprocess.run(
            args, cwd=cwd, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ManagerError(f"Could not run {args[0]}: {exc}") from exc
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or "no details"
        raise ManagerError(f"{' '.join(args)} failed: {detail}")
    return result.stdout.strip()


class Git:
    def __init__(self, path: Path):
        self.path = path

    def call(self, *args: str) -> str:
        return run(["git", "-C", str(self.path), *args])

    def validate_primary(self) -> None:
        if not self.path.is_dir():
            raise ManagerError(f"Local clone is missing: {self.path}")
        trees = self.worktrees()
        if not trees or Path(trees[0]["worktree"]).resolve() != self.path:
            raise ManagerError(f"Configure the primary, non-bare clone, not a worktree: {self.path}")
        if self.call("rev-parse", "--is-bare-repository") != "false":
            raise ManagerError(f"Bare repositories are not supported: {self.path}")

    def worktrees(self) -> list[dict[str, str]]:
        # -z avoids Git's quoting of paths containing whitespace or Unicode.
        fields = self.call("worktree", "list", "--porcelain", "-z").split("\0")
        result = []
        current = {}
        for field in fields:
            if not field:
                if current:
                    result.append(current)
                    current = {}
            else:
                key, _, value = field.partition(" ")
                current[key] = value
        if current:
            result.append(current)
        return result

    def common_dir(self) -> Path:
        return Path(self.call("rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()

    def dirty(self) -> bool:
        # Include untracked files and dirty submodules. Ignored files are checked
        # separately before deletion, since worktree remove --force removes them too.
        return bool(self.call("status", "--porcelain", "--untracked-files=all", "--ignore-submodules=none"))

    def ignored(self) -> bool:
        return bool(self.call("ls-files", "--others", "--ignored", "--exclude-standard"))

    def fetch(self, github: str, number: int, ref: str) -> None:
        self.call(
            "fetch", "--no-tags", f"https://github.com/{github}.git",
            f"+refs/pull/{number}/head:{ref}",
        )

    def ref_exists(self, ref: str) -> bool:
        # A failed rev-parse is not treated as absence: show-ref distinguishes
        # an absent reference (exit 1) from actual Git errors.
        try:
            result = subprocess.run(
                ["git", "-C", str(self.path), "show-ref", "--verify", "--quiet", ref],
                capture_output=True, text=True, timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ManagerError(f"Cannot inspect reference {ref}: {exc}") from exc
        if result.returncode not in (0, 1):
            raise ManagerError(f"Cannot inspect reference {ref}: {result.stderr.strip()}")
        return result.returncode == 0
