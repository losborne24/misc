# Free macOS Shortcuts / Hyperkey setup

Use Apple's built-in **Shortcuts** app. Keyboard Maestro is not required.

## Copy-and-paste scripts (no iCloud signing)

Ready-to-use AppleScript sources are included in this directory:

| File | Action | Hotkey |
|---|---|---|
| [`open-vscode.applescript`](open-vscode.applescript) | Open Chrome's current PR in VS Code | Hyper + . |
| [`open-intellij.applescript`](open-intellij.applescript) | Open in IntelliJ | Hyper + J |
| [`open-opencode.applescript`](open-opencode.applescript) | Open in OpenCode | Hyper + O |
| [`clean-all.applescript`](clean-all.applescript) | Confirm and delete managed PR worktrees | Hyper + D |

These assume `pipx install .` installed the manager at `~/.local/bin/pr`.
If yours is elsewhere, edit that launcher path in each script, or use the
generator below to embed the correct absolute path automatically.

In **Shortcuts**, create a shortcut, add **Run AppleScript**, and paste the
contents of a file. Assign its hotkey in the shortcut's details. Repeat for the
other files. Enable **Allow Running Scripts** in Shortcuts settings and approve
Automation prompts when requested. No signing or iCloud is needed for this path.

## Prepare

Install the PR manager and configure repositories first (see [main README](../README.md)).
From `pr-manager/`, run:

```bash
python3 macos/prepare_shortcuts.py
```

The script prefers this checkout's `.venv/bin/pr`, then `~/.local/bin/pr`.
Override it if necessary:

```bash
python3 macos/prepare_shortcuts.py --pr /absolute/path/to/pr
```

It creates four signed `.shortcut` files and matching, readable `.applescript`
files in `~/Downloads/PR Workspace Shortcuts`. It uses Apple's `shortcuts sign`
command (`anyone` import mode); signing may require Apple's service/network access.
Apple also requires this Mac to be signed into iCloud for signing.
It does not import, run, or assign hotkeys automatically, change permissions,
edit the Shortcuts database, or overwrite existing generated files.
For another run, pass `--output ~/Downloads/PR-Shortcuts-New`.

The shortcuts embed the **absolute launcher path**, avoiding macOS's unrelated
`/usr/bin/pr` printing utility. Keep that installation in place; regenerate if
you move/remove it. A permanent `pipx install .` is preferable to an installation
inside a temporary Git worktree.

## Import and bind

1. Open `~/Downloads/PR Workspace Shortcuts` in Finder.
2. Double-click each `.shortcut` file and approve **Add Shortcut**.
3. Open the imported shortcut's details and select **Add Keyboard Shortcut**
   (depending on macOS, enable **Use as Quick Action** first).
4. Press the corresponding Hyperkey combination:

   | Shortcut name | Hotkey |
   |---|---|
   | PR - VS Code | Hyper + . |
   | PR - IntelliJ | Hyper + J |
   | PR - OpenCode | Hyper + O |
   | PR - Clean All | Hyper + D |

   Hyperkey usually emits Control+Option+Shift+Command. Match your actual mapping.

5. Enable **Shortcuts → Settings → Advanced → Allow Running Scripts** if asked.
6. Approve Automation prompts for Shortcuts → Terminal and Terminal → Chrome.

No Accessibility permission is needed by these scripts themselves. Hotkey
availability and permissions are managed by macOS/Hyperkey.

## Use

With a GitHub PR active in Chrome, press the appropriate open hotkey. Terminal
runs the manager, which retrieves Chrome's active tab URL and launches the IDE.
The same workspace is reused across IDEs.

After opening VS Code or IntelliJ, the manager also selects its PR sidebar.
Grant **Terminal** Accessibility permission in System Settings → Privacy &
Security → Accessibility for this menu automation. Without it, the IDE still
opens and the manager prints a warning. This is separate from the Automation
permissions for controlling Chrome and Terminal.

Hyper + D opens **interactive Terminal** for `pr clean --all`. Review the summary
and type `yes`; if local data exists, also type `DELETE`. The shortcut never
confirms deletion for you.

For a safe first test, run `pr clean --dry-run` using the manager's absolute path.
Do not run the cleanup shortcut just to test whether it is installed.

### Without iCloud

Generate just the four readable scripts, without signing or network access:

```bash
python3 macos/prepare_shortcuts.py --scripts-only \
  --output ~/Downloads/PR-Workspace-AppleScripts
```

In Shortcuts, click **+**, add a **Run AppleScript** action, and paste the
contents of the corresponding `.applescript` file. Name it using the table above
and assign its keyboard shortcut. Repeat for the other three actions.
The source files also work in Keyboard Maestro or Script Editor.
