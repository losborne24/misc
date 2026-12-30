#!/usr/bin/env python3
"""Generate importable macOS Shortcuts without editing the Shortcuts database."""

import argparse
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid


ACTIONS = {
    "PR - VS Code": ["open", "--browser", "--ide", "vscode"],
    "PR - IntelliJ": ["open", "--browser", "--ide", "intellij"],
    "PR - OpenCode": ["open", "--browser", "--ide", "opencode"],
    "PR - Clean All": ["clean", "--all"],
}


def applescript(pr: Path, arguments: list[str]) -> str:
    command = (
        'export PATH="$HOME/.local/bin:$HOME/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"; '
        + shlex.join([str(pr), *arguments])
    )
    literal = '"' + command.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'
    return (
        "on run {input, parameters}\n"
        '    tell application "Terminal"\n'
        "        activate\n"
        f"        do script {literal}\n"
        "    end tell\n"
        "    return input\n"
        "end run\n"
    )


def workflow(name: str, script: str) -> dict:
    return {
        "WFWorkflowName": name,
        "WFWorkflowMinimumClientVersion": 900,
        "WFWorkflowTypes": [],
        "WFWorkflowInputContentItemClasses": [],
        "WFWorkflowActions": [{
            "WFWorkflowActionIdentifier": "is.workflow.actions.runapplescript",
            "WFWorkflowActionParameters": {
                "Script": script,
                "UUID": str(uuid.uuid4()).upper(),
            },
        }],
    }


def prepare(pr: Path, output: Path, *, scripts_only: bool = False) -> None:
    if sys.platform != "darwin":
        raise ValueError("This setup requires macOS.")
    if not scripts_only and not shutil.which("shortcuts"):
        raise ValueError("Signing requires the shortcuts command; use --scripts-only for manual setup.")
    if not pr.is_file():
        raise ValueError(f"PR manager launcher not found: {pr}. Install it first or pass --pr /absolute/path/to/pr.")
    help_result = subprocess.run([str(pr), "--help"], capture_output=True, text=True, timeout=15)
    if help_result.returncode or "Local GitHub PR workspaces" not in help_result.stdout:
        raise ValueError(f"{pr} is not the PR manager. macOS also ships an unrelated /usr/bin/pr.")
    for name in ACTIONS:
        for extension in (("applescript",) if scripts_only else ("applescript", "shortcut")):
            path = output / f"{name}.{extension}"
            if path.exists() or path.is_symlink():
                raise ValueError(f"Refusing to overwrite {path}. Choose a new --output directory.")
    output.mkdir(parents=True, exist_ok=True)
    for name, arguments in ACTIONS.items():
        with (output / f"{name}.applescript").open("x") as file:
            file.write(applescript(pr, arguments))
    if scripts_only:
        print(f"Prepared four AppleScripts in {output}")
        print("Create four Shortcuts with Run AppleScript actions and paste the matching source.")
        return
    with tempfile.TemporaryDirectory(prefix="pr-shortcuts-") as temporary:
        for name, arguments in ACTIONS.items():
            script = applescript(pr, arguments)
            unsigned = Path(temporary) / f"{name}.shortcut"
            unsigned.write_bytes(plistlib.dumps(workflow(name, script)))
            signed = output / f"{name}.shortcut"
            subprocess.run([
                "shortcuts", "sign", "--mode", "anyone",
                "--input", str(unsigned), "--output", str(signed),
            ], check=True, timeout=120)
            print(f"Prepared {signed}")
    print("\nOpen each .shortcut file, approve Add Shortcut, then assign its keyboard shortcut.")
    print("Nothing was imported or run automatically; cleanup still requires confirmation.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    local_venv = Path(__file__).resolve().parents[1] / ".venv/bin/pr"
    default_pr = local_venv if local_venv.is_file() else Path.home() / ".local/bin/pr"
    parser.add_argument("--pr", type=Path, default=default_pr, help="Installed PR manager executable")
    parser.add_argument("--output", type=Path, default=Path.home() / "Downloads/PR Workspace Shortcuts")
    parser.add_argument("--scripts-only", action="store_true", help="Generate AppleScript source without signing (no iCloud needed)")
    args = parser.parse_args(argv)
    try:
        prepare(args.pr.expanduser().absolute(), args.output.expanduser().absolute(),
                scripts_only=args.scripts_only)
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
