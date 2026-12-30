from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

from .config import Config, Repository
from .errors import ManagerError
from .git import run


def parse_pr_url(value: str) -> tuple[str, int]:
    try:
        url = urlsplit(value)
    except ValueError as exc:
        raise ManagerError(f"Invalid GitHub PR URL: {exc}") from exc
    match = re.fullmatch(r"/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)(?:/(?:files|commits|checks))?/?", url.path)
    if url.scheme != "https" or url.netloc.lower() != "github.com" or not match:
        raise ManagerError("Expected https://github.com/owner/repository/pull/123.")
    return f"{match[1]}/{match[2]}", int(match[3])


def resolve_pr(config: Config, value: str, repo_name: str | None) -> tuple[Repository, int]:
    if re.fullmatch(r"[1-9][0-9]*", value):
        if not repo_name:
            raise ManagerError("A numeric PR requires --repo <configured-name>.")
        return config.repository(repo_name), int(value)
    slug, number = parse_pr_url(value)
    repo = config.github_repository(slug)
    if repo_name and repo_name != repo.name:
        raise ManagerError("--repo conflicts with the repository in the PR URL.")
    return repo, number


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    state: str
    head: str
    base: str


def metadata(repo: Repository, number: int) -> PullRequest:
    output = run([
        "gh", "pr", "view", str(number), "--repo", repo.github,
        "--json", "number,title,state,headRefName,baseRefName",
    ])
    try:
        data = json.loads(output)
        pr = PullRequest(
            data["number"], data["title"], data["state"],
            data["headRefName"], data["baseRefName"],
        )
        if pr.number != number or pr.state not in {"OPEN", "MERGED", "CLOSED"}:
            raise ValueError("unexpected PR number or state")
        if not all(isinstance(v, str) for v in (pr.title, pr.head, pr.base)):
            raise ValueError("invalid metadata fields")
        return pr
    except (ValueError, KeyError, TypeError) as exc:
        raise ManagerError(f"Invalid GitHub metadata for {repo.github}#{number}: {exc}") from exc
