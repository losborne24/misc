from dataclasses import dataclass
import os
from pathlib import Path
import re
import shlex

import yaml

from .errors import ManagerError


@dataclass(frozen=True)
class Repository:
    name: str
    path: Path
    github: str


@dataclass
class Config:
    workspace_root: Path
    repositories: dict[str, Repository]
    ides: dict[str, list[str]]

    def repository(self, name: str) -> Repository:
        try:
            return self.repositories[name]
        except KeyError:
            raise ManagerError(f"Repository {name!r} is not configured.") from None

    def github_repository(self, slug: str) -> Repository:
        matches = [r for r in self.repositories.values() if r.github.lower() == slug.lower()]
        if len(matches) != 1:
            raise ManagerError(f"Configure exactly one repository mapping for {slug}.")
        return matches[0]


def _path(value: object, base: Path) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ManagerError("Configuration paths must be nonempty strings.")
    path = Path(os.path.expandvars(value)).expanduser()
    return (base / path).resolve()


def load_config(path: Path) -> Config:
    path = path.expanduser().resolve()
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as exc:
        raise ManagerError(f"Cannot read configuration {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ManagerError("Configuration must be a YAML mapping.")
    root = _path(data.get("workspace_root"), path.parent)
    raw_repos = data.get("repositories")
    if not isinstance(raw_repos, dict) or not raw_repos:
        raise ManagerError("Configure at least one repository.")
    repos = {}
    for name, value in raw_repos.items():
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name):
            raise ManagerError(f"Unsafe repository name: {name!r}.")
        if not isinstance(value, dict):
            raise ManagerError(f"Repository {name} must be a mapping.")
        slug = value.get("github")
        if not isinstance(slug, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", slug):
            raise ManagerError(f"Repository {name} needs github: owner/repository.")
        local = _path(value.get("path"), path.parent)
        if root == local or root in local.parents or local in root.parents:
            raise ManagerError("workspace_root and primary clone paths must not overlap.")
        repos[name] = Repository(name, local, slug)
    if len({r.github.lower() for r in repos.values()}) != len(repos):
        raise ManagerError("GitHub repository mappings must be unique.")
    commands = {"vscode": "code", "intellij": "idea", "opencode": "opencode"}
    overrides = data.get("ides", {})
    if not isinstance(overrides, dict):
        raise ManagerError("ides must be a mapping.")
    commands.update(overrides)
    ides = {}
    for name, command in commands.items():
        try:
            args = shlex.split(command) if isinstance(command, str) else command
        except ValueError as exc:
            raise ManagerError(f"Invalid IDE command for {name}: {exc}") from exc
        if not isinstance(args, list) or not args or not all(isinstance(a, str) and a for a in args):
            raise ManagerError(f"Invalid IDE command for {name}.")
        ides[name] = args
    return Config(root, repos, ides)
