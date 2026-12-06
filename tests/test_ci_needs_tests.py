"""scripts/ci_needs_tests.py: CI skips its tests only when they've already run on the same files,
or when nothing but the version changed."""

import importlib.util
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

spec = importlib.util.spec_from_file_location("ci_needs_tests", ROOT / "scripts" / "ci_needs_tests.py")
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def run(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository holding the real version files and one other file, at 1.0.0."""
    repo = tmp_path / "repo"
    for name, _, _ in ci._bump_version().PLACES:
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, repo / name)
    (repo / "code.py").write_text("x = 1\n")
    run(repo.parent, "init", "-q", "-b", "main", str(repo))
    run(repo, "config", "user.email", "ci@example.com")
    run(repo, "config", "user.name", "CI")
    ci._bump_version().bump("1.0.0", repo)
    run(repo, "add", "-A")
    run(repo, "commit", "-qm", "start")
    return repo


def commit(repo: Path, message: str) -> str:
    run(repo, "add", "-A")
    run(repo, "commit", "-qm", message)
    return run(repo, "rev-parse", "HEAD")


def test_a_version_bump_alone_skips_the_tests(repo):
    base = run(repo, "rev-parse", "HEAD")
    ci._bump_version().bump("1.1.0", repo)
    head = commit(repo, "Version 1.1.0")
    assert ci.decide("pull_request", base, head, repo)[0] is False
    assert ci.decide("push", repo=repo)[0] is False


def test_a_version_file_changed_another_way_runs_them(repo):
    base = run(repo, "rev-parse", "HEAD")
    lock = repo / "gui" / "package-lock.json"
    lock.write_text(lock.read_text().replace('"lockfileVersion"', '"lockfileVersion "', 1))
    head = commit(repo, "a dependency")
    assert ci.decide("pull_request", base, head, repo)[0] is True


def test_a_bump_with_another_change_runs_them(repo):
    base = run(repo, "rev-parse", "HEAD")
    ci._bump_version().bump("1.1.0", repo)
    (repo / "code.py").write_text("x = 2\n")
    head = commit(repo, "Version and code")
    assert ci.decide("pull_request", base, head, repo)[0] is True


def test_a_merge_of_an_up_to_date_branch_skips_them(repo):
    run(repo, "checkout", "-qb", "feature")
    (repo / "code.py").write_text("x = 2\n")
    commit(repo, "feature")
    run(repo, "checkout", "-q", "main")
    run(repo, "merge", "-q", "--no-ff", "feature", "-m", "Merge feature")
    test, why = ci.decide("push", repo=repo)
    assert test is False
    assert "pull request had them" in why


def test_a_merge_after_main_moved_on_runs_them(repo):
    run(repo, "checkout", "-qb", "feature")
    (repo / "code.py").write_text("x = 2\n")
    commit(repo, "feature")
    run(repo, "checkout", "-q", "main")
    (repo / "other.py").write_text("y = 1\n")
    commit(repo, "another change on main")
    run(repo, "merge", "-q", "--no-ff", "feature", "-m", "Merge feature")
    assert ci.decide("push", repo=repo)[0] is True


def test_other_events_and_faults_run_them(repo, monkeypatch, tmp_path):
    assert ci.decide("schedule", repo=repo)[0] is True
    assert ci.decide("workflow_dispatch", repo=repo)[0] is True
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("PR_BASE", "no-such-commit")
    monkeypatch.setenv("PR_HEAD", "nor-this")
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert ci.main() == 0
    assert out.read_text() == "test=true\n"
