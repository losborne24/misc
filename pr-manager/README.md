# Local PR workspace manager

A small Python CLI that shares one isolated Git worktree per GitHub PR across
VS Code, IntelliJ IDEA and OpenCode. No background service or browser extension.

## Prerequisites and installation

- Python 3.10+, Git 2.31+, and [GitHub CLI](https://cli.github.com/).
- Existing **primary, non-bare** local clones of your configured repositories.
- GitHub authentication: run `gh auth login`. For private HTTPS repositories,
  run `gh auth setup-git` yourself if Git cannot authenticate. The manager never
  changes global Git configuration. It records only the GitHub PR association on
  its own dedicated local PR branches.
- IDE launchers on `PATH`: `code`, `idea`, and/or `opencode`.

From this directory:

```bash
pipx install .
mkdir -p ~/.config/pr-manager
cp config.example.yaml ~/.config/pr-manager/config.yaml
```

Alternatively, install in a virtual environment and use its `bin/pr`:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/pr --help
```

Only the chosen IDE launcher is required for `open`; `clean` does not require
GitHub access, `gh`, or an IDE.

## Configuration

Edit `~/.config/pr-manager/config.yaml`:

```yaml
workspace_root: ~/pr-workspaces
repositories:
  Treasury-UI:
    path: ~/projects/Treasury-UI
    github: tradingtechnologies/Treasury-UI
  Backend:
    path: ~/projects/Backend
    github: tradingtechnologies/Backend
ides:
  vscode: code
  intellij: idea
  opencode: opencode
```

Mappings are not hardcoded. PR URLs resolve by their `owner/repository`.
Paths support `~` and environment variables; relative paths are relative to the
configuration file. The workspace root must not overlap a primary clone.
Use a single local workspace root, not a network filesystem.

Override the file with `PR_MANAGER_CONFIG` or a global flag **before** the command:

```bash
pr --config ~/my-config.yaml list
```

IDE commands can be argument lists, e.g. `vscode: [code, --new-window]`.
They are never evaluated as shell commands; no shell functions, `&&`, or path
placeholders. Absolute executable paths are useful for Keyboard Maestro.

## Commands

```bash
pr open https://github.com/tradingtechnologies/Treasury-UI/pull/1618
pr open 1618 --repo Treasury-UI
pr open 1618 --repo Treasury-UI --ide vscode
pr open 1618 --repo Treasury-UI --ide intellij
pr open 1618 --repo Treasury-UI --ide opencode
pr open --browser --ide vscode

pr list
pr clean --dry-run
pr clean --all
pr clean --repo Treasury-UI
pr clean --repo Treasury-UI --dry-run
```

`open` defaults to VS Code. A worktree lives at
`~/pr-workspaces/Treasury-UI/1618`, on branch `pr/1618`. The manager uses
`gh pr view` for title, state, source and target branch, then fetches GitHub's
`refs/pull/1618/head` into `refs/pr/1618`. Fork PRs work without adding a remote.
The primary clone's checked-out branch and working files are never changed.
Opening merged or closed PRs is supported while GitHub still exposes the PR ref.

Every open also binds the managed `pr/N` branch to its GitHub PR using the
GitHub Pull Requests extension's native local Git metadata:
`branch.pr/N.github-pr-owner-number = owner#repository#N`. Existing worktrees are
rebound too, including those with uncommitted files; this changes no files or
upstreams. Switched/detached branches and locked worktrees are left alone. If the
metadata cannot be written, the tool warns and still opens the workspace.

Install VS Code's **GitHub Pull Requests** extension and sign in inside VS Code
to use its PR review sidebar. The binding lets the extension identify the PR;
it does not install the extension or sign you in. The same
metadata is harmless when opening the workspace in IntelliJ or OpenCode.

On reuse:

- Modified, staged, or untracked files: preserve everything and skip updating.
- Clean: fetch and fast-forward only. Never reset, rebase or automatically merge
  divergent histories. Local commits and rewritten upstream history are preserved.
- Ignored files cannot be overwritten by an update.
- Fetch/update failure: warn and open the existing valid workspace anyway.
- Switched/detached branch or locked worktree: open without updating.
- Missing directory: recover the registered branch, preserving its commits.
- Stale worktree back-pointer: repair with `git worktree repair` after checking
  ownership. Corrupt/missing Git administrative data is reported, not guessed at.

`list` reports repository, PR number, live GitHub state (`OPEN`, `MERGED`,
`CLOSED`), local changes, title and path. Missing directories appear as `MISSING`.
If GitHub is unavailable, cached metadata is shown with state `UNKNOWN`, an error
is printed, and the command exits nonzero.

## Cleanup and safety

`pr clean --all` is the main cleanup operation. It displays each candidate and
its branch/reference, then asks you to type `yes`. If any candidate has modified,
staged, untracked or ignored files, or local-only commits, you must also type
`DELETE`. Declining either prompt cancels the whole operation.

**Confirmed deletion is permanent**, including ignored files (such as local
configuration and build output) and local-only commits. Close editors and stop
agents/builds before cleanup. Git status is checked again immediately before each
removal, but the tool cannot prevent another process writing files concurrently.
There is intentionally no `--force`, `--yes`, or piped confirmation bypass.

- Only workspaces recorded in `workspace_root/.pr-manager.json` are managed.
  Existing paths, branches and PR refs are never silently adopted.
- Never scans arbitrary directories for deletion. Unregistered worktrees are
  ignored, even if they happen to use similar names.
- Checks exact expected paths, root containment, repository identity, primary
  clone protection and branch ownership. Symlinked workspace paths are refused.
- Locked worktrees, branches used elsewhere, switched branches, configuration
  mismatches, and corrupt registries are protected and reported.
- Uses `git worktree remove`, followed by deletion of just the associated
  `pr/N` branch and `refs/pr/N` ref. No recursive filesystem deletion.
- Missing directories and partial cleanup failures remain recoverable via the
  registry. Failures are reported individually; other candidates continue.
- `worktree remove` removes the corresponding Git registration itself. Global
  `git worktree prune` is deliberately unnecessary: it could prune unrelated
  missing worktrees. Recovery also removes only the specific stale registration.
- Registry writes are atomic; a local directory lock prevents overlapping
  manager commands. Failed creates are recorded so they can be retried or cleaned.
- Dry runs do not fetch, update Git, write the registry, or create directories.

Keep the registry; do not manually edit it or move workspaces. Keep repository
mappings configured until their workspaces are cleaned. A removed/changed mapping
causes cleanup to skip its old entries rather than risk deleting the wrong files.
The registry is ownership bookkeeping, not a security boundary against someone
who can rewrite your local files.

## IDE setup

- **VS Code:** run “Shell Command: Install 'code' command in PATH” from its
  command palette.
- **IntelliJ:** use the JetBrains Toolbox shell launcher, or configure a launcher
  script that accepts a directory, e.g. `/usr/local/bin/idea`. If using a JetBrains
  macOS application directly, a command list such as
  `intellij: [open, -a, IntelliJ IDEA]` also accepts the workspace path.
- **OpenCode:** install its CLI; it runs interactively with the workspace as its
  current directory. Use a terminal, not a background shell action.

On **macOS**, after launching VS Code or IntelliJ, `pr open` also selects the PR
sidebar using the IDE's menus: **GitHub Pull Request** in VS Code, **Pull Requests**
in IntelliJ. IntelliJ's bundled GitHub plugin must be enabled and signed in; its
tool window shows the repository's PRs (the VS Code branch association is not
an IntelliJ-specific PR-detail link).

The app running `pr` (normally **Terminal** for the Hyperkey shortcuts) needs
**System Settings → Privacy & Security → Accessibility** permission for this
menu automation. OpenCode's Accessibility permission does not grant Terminal
the same permission. The helper waits up to 30 seconds for a window matching the
workspace directory name; ambiguous windows or missing permission/plugin/menu
produce a warning, without closing the IDE or changing files. It uses the
standard English menus and default workspace window titles; custom launchers,
remote desktops or renamed windows may require selecting the view manually.
No checkout command is sent to either IDE. Other platforms and OpenCode keep
their existing launch behavior without sidebar automation.

## Keyboard Maestro / Hyperkey (macOS)

**Free alternative:** the built-in macOS Shortcuts app can run all four actions.
See [macos/README.md](macos/README.md) for the shortcut generator and import steps;
Keyboard Maestro is optional.

Configure Hyperkey to emit your Hyper modifiers (commonly Control+Option+Shift+
Command), then create four Keyboard Maestro macros. No integration service is
needed.

| Trigger | Command |
|---|---|
| Hyper + . | `pr open --browser --ide vscode` |
| Hyper + J | `pr open --browser --ide intellij` |
| Hyper + O | `pr open --browser --ide opencode` |
| Hyper + D | `pr clean --all` |

`--browser` reads Chrome's active tab using:

```applescript
tell application "Google Chrome"
    return URL of active tab of front window
end tell
```

Only GitHub PR URLs are accepted (also `/files`, `/commits`, `/checks`, query
strings and fragments). macOS may ask for Automation permission to control Chrome.
If Chrome has no window or the tab is not a PR, the command reports an error.
You can instead use Keyboard Maestro's “Execute AppleScript” to save that URL
into a variable, then pass it as a **quoted** CLI argument.

For all four macros, the simplest setup is an “Execute AppleScript” action that
opens **Terminal** and runs the command interactively:

```applescript
tell application "Terminal"
    activate
    do script "export PATH=\"$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH\"; pr clean --all"
end tell
```

Replace `pr clean --all` with each open command for the other three macros.
Adjust `PATH` (or use the absolute path to `pr`) for your installation. Terminal
must also find the IDE launchers and authenticated `gh`.

**Hyper + D must open a terminal** so you can review and confirm cleanup.
A background Keyboard Maestro shell action has no interactive stdin and is
intentionally refused. OpenCode likewise needs an interactive terminal.

## Development and tests

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '.[test]'
.venv/bin/python -m pytest -q
```

Tests use temporary local Git repositories, isolated Git configuration and mocked
GitHub/IDE calls. They do not contact GitHub, launch your IDEs, or modify configured
project repositories.
