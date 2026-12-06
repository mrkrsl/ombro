"""Say whether a CI run needs its tests: writes `test=true` or `test=false` to $GITHUB_OUTPUT.

CI tests a change on its pull request and again on main once merged. The second run only
repeats the first when the merge left the files exactly as the pull request had them, and a
pull request that only sets the version (scripts/bump_version.py) has nothing to test. Both
are skipped. Anything else, including any error here, runs the tests.

Reads GITHUB_EVENT_NAME, and PR_BASE and PR_HEAD for a pull request. Needs the full history.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def git(*args: str, cwd: Path | str | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _bump_version():
    spec = importlib.util.spec_from_file_location("bump_version", ROOT / "scripts" / "bump_version.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def only_version_bump(base: str, head: str, repo: Path = ROOT) -> bool:
    """True when `head` is `base` with nothing changed but the version, as bump_version.py sets it."""
    bump_version = _bump_version()
    # As commit ids, not names: the copy below has a HEAD of its own.
    base, head = git("rev-parse", base, cwd=repo), git("rev-parse", head, cwd=repo)
    changed = set(git("diff", "--name-only", base, head, cwd=repo).splitlines())
    if not changed or not changed <= {name for name, _, _ in bump_version.PLACES}:
        return False
    init = git("show", f"{head}:src/ombro/__init__.py", cwd=repo)
    found = re.search(r'^__version__ = "([^"]+)"', init, re.MULTILINE)
    if not found:
        return False
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "base"
        git("worktree", "add", "--detach", str(copy), base, cwd=repo)
        try:
            bump_version.bump(found.group(1), copy)
            git("add", "-A", cwd=copy)
            same = subprocess.run(["git", "diff", "--cached", "--quiet", head], cwd=copy).returncode == 0
        finally:
            git("worktree", "remove", "--force", str(copy), cwd=repo)
    return same


def decide(
    event: str, pr_base: str = "", pr_head: str = "", repo: Path = ROOT, commit: str = "HEAD"
) -> tuple[bool, str]:
    """(needs tests, why). `commit` is what a push put on main."""
    if event == "push":
        parents = git("rev-list", "--parents", "-n", "1", commit, cwd=repo).split()[1:]
        if len(parents) == 2 and git("rev-parse", f"{commit}^{{tree}}", cwd=repo) == git(
            "rev-parse", f"{parents[1]}^{{tree}}", cwd=repo
        ):
            return False, "the merge left the files as the pull request had them, and its CI passed"
        if len(parents) >= 1 and only_version_bump(parents[0], commit, repo):
            return False, "only the version changed"
    elif event == "pull_request" and pr_base and pr_head:
        base = git("merge-base", pr_base, pr_head, cwd=repo)
        if only_version_bump(base, pr_head, repo):
            return False, "only the version changed"
    return True, "a change to test"


def main() -> int:
    try:
        test, why = decide(
            os.environ.get("GITHUB_EVENT_NAME", ""), os.environ.get("PR_BASE", ""), os.environ.get("PR_HEAD", "")
        )
    except Exception as e:  # never let a fault here skip the tests
        test, why = True, f"couldn't tell ({e})"
    print(f"Tests {'run' if test else 'skipped'}: {why}")
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a") as f:
            f.write(f"test={'true' if test else 'false'}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
