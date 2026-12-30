import argparse
import os
from pathlib import Path
import sys

from . import github, ide
from .config import load_config
from .errors import ManagerError
from .git import require_command, run
from .workspace import Workspaces, registry


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(prog="pr", description="Local GitHub PR workspaces")
    result.add_argument("--config", type=Path, default=Path(os.environ.get(
        "PR_MANAGER_CONFIG", "~/.config/pr-manager/config.yaml")),
        help="YAML config path (or PR_MANAGER_CONFIG)")
    commands = result.add_subparsers(dest="command", required=True)
    opening = commands.add_parser("open", help="Create/reuse a PR workspace and launch an IDE")
    opening.add_argument("pr", nargs="?", help="GitHub PR URL or PR number")
    opening.add_argument("--repo", help="Configured repository name")
    opening.add_argument("--ide", default="vscode", help="Configured IDE name (default: vscode)")
    opening.add_argument("--browser", action="store_true", help="Read the active Google Chrome tab on macOS")
    commands.add_parser("list", help="List managed workspaces and live GitHub PR states")
    cleaning = commands.add_parser("clean", help="Remove managed workspaces after confirmation")
    group = cleaning.add_mutually_exclusive_group()
    group.add_argument("--all", action="store_true", help="Clean all configured repositories")
    group.add_argument("--repo", help="Clean one configured repository")
    cleaning.add_argument("--dry-run", action="store_true", help="Preview only (defaults to all repositories)")
    return result


def browser_url() -> str:
    if sys.platform != "darwin":
        raise ManagerError("--browser requires macOS and Google Chrome.")
    require_command("osascript")
    return run(["osascript", "-e",
                'tell application "Google Chrome" to return URL of active tab of front window'])


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _list(config) -> int:
    failures = 0
    require_command("gh")
    with registry(config) as store:
        manager = Workspaces(config, store)
        if not store.entries:
            print("No managed PR workspaces.")
            return 0
        print("REPOSITORY\tPR\tSTATE\tLOCAL\tTITLE\tWORKSPACE")
        for entry in store.entries:
            state, local, title = entry.state, "UNKNOWN", entry.title
            try:
                repo, _, _ = manager.validate(entry)
                status = manager.inspect(entry)
                local = "MISSING" if not status.exists else ("MODIFIED" if status.dirty else "CLEAN")
                pr = github.metadata(repo, entry.number)
                state, title = pr.state, pr.title
            except ManagerError as exc:
                failures += 1
                state = f"UNKNOWN (cached: {entry.state})"
                print(f"{entry.repository}#{entry.number}: {exc}", file=sys.stderr)
            print("\t".join(map(_one_line, [
                entry.repository, str(entry.number), state, local, title, entry.path,
            ])))
    return bool(failures)


def _confirm(prompt: str, expected: str) -> bool:
    if not sys.stdin.isatty():
        raise ManagerError("Cleanup requires an interactive terminal. Use a terminal window for the Hyperkey shortcut; preview with --dry-run.")
    try:
        return input(prompt).strip() == expected
    except EOFError:
        return False


def _clean(config, args) -> int:
    if not (args.all or args.repo or args.dry_run):
        raise ManagerError("Choose clean --all, clean --repo <name>, or clean --dry-run.")
    if args.repo:
        config.repository(args.repo)
    failures = 0
    with registry(config) as store:
        manager = Workspaces(config, store)
        entries = [e for e in store.entries if not args.repo or e.repository == args.repo]
        if not entries:
            print("No managed PR workspaces to remove.")
            return 0
        candidates = []
        for entry in entries:
            try:
                status = manager.inspect(entry)
                if status.locked or not status.branch_matches:
                    raise ManagerError("Workspace is locked or no longer on its managed branch.")
                risk = status.dirty or status.ignored or bool(status.local_commits)
                details = []
                if not status.exists:
                    details.append("missing directory")
                if status.dirty:
                    details.append("MODIFIED/STAGED/UNTRACKED files")
                if status.ignored:
                    details.append("IGNORED files")
                if status.local_commits == -1:
                    details.append("LOCAL branch with no fetched PR reference")
                elif status.local_commits:
                    details.append(f"{status.local_commits} LOCAL commits not in fetched PR")
                print(f"{entry.repository}#{entry.number}: {entry.path} [{', '.join(details) or 'clean'}]")
                print(f"  Remove branch {entry.branch} and reference {entry.ref}")
                candidates.append((entry, risk))
            except (ManagerError, OSError) as exc:
                failures += 1
                print(f"SKIP {entry.repository}#{entry.number}: {exc}", file=sys.stderr)
        if args.dry_run:
            print(f"Dry run: {len(candidates)} workspace(s) would be removed; no changes made.")
            return bool(failures)
        if not candidates:
            return bool(failures)
        print("Deletion removes the listed directories, their contents, branches and PR references.")
        if not _confirm(f"Remove {len(candidates)} managed workspace(s)? Type yes: ", "yes"):
            print("Cancelled. No workspaces removed.")
            return 0
        risky = any(risk for _, risk in candidates)
        if risky and not _confirm("Local data listed above will be permanently lost. Type DELETE to confirm: ", "DELETE"):
            print("Cancelled. No workspaces removed.")
            return 0
        for entry, risk in candidates:
            try:
                manager.remove(entry, allow_data_loss=risk)
                print(f"Removed {entry.repository}#{entry.number}")
            except (ManagerError, OSError) as exc:
                failures += 1
                print(f"FAILED {entry.repository}#{entry.number}: {exc}", file=sys.stderr)
    return bool(failures)


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        require_command("git")
        config = load_config(args.config)
        if args.command == "list":
            return _list(config)
        if args.command == "clean":
            return _clean(config, args)
        if args.browser and args.pr:
            raise ManagerError("Use a PR argument or --browser, not both.")
        if not args.pr and not args.browser:
            raise ManagerError("Provide a PR URL/number or use --browser.")
        require_command("gh")
        ide.command(config, args.ide)  # Fail before creating a workspace.
        repo, number = github.resolve_pr(config, browser_url() if args.browser else args.pr, args.repo)
        pr = github.metadata(repo, number)
        with registry(config, write=True) as store:
            path = Workspaces(config, store).open(repo, pr)
        print(f"Opening {path} in {args.ide}")
        ide.launch(config, args.ide, path)  # Release the lock before interactive OpenCode.
        return 0
    except (ManagerError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
