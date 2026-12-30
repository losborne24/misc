from pathlib import Path
import subprocess
import sys

from .config import Config
from .errors import ManagerError
from .git import require_command, run


def command(config: Config, name: str) -> list[str]:
    if name not in config.ides:
        raise ManagerError(f"IDE {name!r} is not configured.")
    args = config.ides[name]
    require_command(args[0])
    return args


def focus_pr_view(name: str, workspace: Path) -> None:
    if sys.platform != "darwin" or name not in {"vscode", "intellij"}:
        return
    try:
        require_command("osascript")
        run(["osascript", str(Path(__file__).with_name("focus_pr_view.applescript")),
             name, workspace.name])
    except ManagerError as exc:
        print(f"Warning: {name} opened, but its PR sidebar could not be selected: {exc}", file=sys.stderr)


def launch(config: Config, name: str, workspace: Path) -> None:
    args = command(config, name)
    # OpenCode is interactive and inherits the terminal; IDE launchers normally
    # return immediately. No shell or shell interpolation is used.
    invocation = args if name == "opencode" else [*args, str(workspace)]
    try:
        result = subprocess.run(invocation, cwd=workspace)
    except OSError as exc:
        raise ManagerError(f"Cannot launch {name}: {exc}") from exc
    if result.returncode:
        raise ManagerError(f"{name} exited with status {result.returncode}. Workspace was preserved.")
    focus_pr_view(name, workspace)
