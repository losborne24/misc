"""Exercise the installed entry point and real fetch/remove commands offline."""

import json
import os
from pathlib import Path
import pty
import subprocess
import sys

from pr_manager.git import Git


def test_installed_cli_end_to_end(env, tmp_path, monkeypatch):
    launchers = tmp_path / "bin"
    launchers.mkdir()
    gh = launchers / "gh"
    payload = json.dumps({
        "number": 12, "title": "Offline process test", "state": "OPEN",
        "headRefName": "feature", "baseRefName": "main",
    })
    gh.write_text(f"#!{sys.executable}\nprint({payload!r})\n")
    gh.chmod(0o755)
    # The real sidebar selector is macOS UI automation. Keep this process-level
    # test offline and isolated from the user's running IDEs.
    osascript = launchers / "osascript"
    osascript.write_text("#!/bin/sh\nexit 0\n")
    osascript.chmod(0o755)
    monkeypatch.setenv("PATH", f"{launchers}{os.pathsep}{os.environ['PATH']}")
    # Rewrite just this test process's fetch URL to a local repo. No config writes.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", f"url.{env.source}.insteadOf")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "https://github.com/org/ui.git")
    Git(env.source).call("update-ref", "refs/pull/12/head", "HEAD")

    pr = Path(sys.executable).parent / "pr"
    base = [str(pr), "--config", str(env.config_path)]

    def invoke(*args):
        result = subprocess.run([*base, *args], text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr
        return result.stdout

    assert "Opening" in invoke("open", "https://github.com/org/ui/pull/12")
    path = env.config.workspace_root / "UI/12"
    assert Git(path).call("branch", "--show-current") == "pr/12"
    assert Git(path).call("config", "--local", "--get", "branch.pr/12.github-pr-owner-number") == "org#ui#12"
    Git(path).call("config", "--local", "--unset-all", "branch.pr/12.github-pr-owner-number")
    latest = env.commit()
    Git(env.source).call("update-ref", "refs/pull/12/head", latest)
    invoke("open", "12", "--repo", "UI")
    assert Git(path).call("config", "--local", "--get", "branch.pr/12.github-pr-owner-number") == "org#ui#12"
    assert Git(path).call("rev-parse", "HEAD") == latest
    assert "Offline process test" in invoke("list")
    assert "Dry run: 1" in invoke("clean", "--dry-run")
    assert path.exists()

    # A real terminal stdin proves the prompt works without weakening the
    # production noninteractive safeguard.
    master, slave = pty.openpty()
    try:
        process = subprocess.Popen(
            [*base, "clean", "--all"], stdin=slave,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        os.close(slave)
        slave = None
        os.write(master, b"yes\n")
        stdout, stderr = process.communicate(timeout=30)
        assert process.returncode == 0, stderr
        assert "Removed UI#12" in stdout
    finally:
        if slave is not None:
            os.close(slave)
        os.close(master)
    assert not path.exists()
    assert env.repo.exists()
    assert not Git(env.repo).ref_exists("refs/heads/pr/12")
    assert not Git(env.repo).ref_exists("refs/pr/12")
