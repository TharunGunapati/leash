import json
import subprocess
import sys
from pathlib import Path

import pytest

from leash import cli, core


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.com")
    git(tmp_path, "config", "user.name", "Test")
    (tmp_path / "src" / "login").mkdir(parents=True)
    (tmp_path / "src" / "login" / "button.py").write_text("color = 'blue'\n")
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "schema.sql").write_text("CREATE TABLE users (id INT);\n")
    (tmp_path / "README.md").write_text("# demo\n")
    (tmp_path / ".gitignore").write_text("*.log\n")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "init")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def paths(changes):
    return sorted(c.path for c in changes)


# ----------------------------------------------------------------------- scope


@pytest.mark.parametrize(
    "path, patterns, expected",
    [
        ("src/login/button.py", ["src/login"], True),
        ("src/login/button.py", ["src/login/"], True),
        ("src/login/button.py", ["./src/login"], True),
        ("src/loginx/a.py", ["src/login"], False),
        ("src/login/button.py", ["src/*/button.py"], True),
        ("docs/a.md", ["*.md"], True),
        ("db/schema.sql", ["src"], False),
        ("anything/at/all.txt", ["."], True),
        ("README.md", ["README.md"], True),
    ],
)
def test_in_scope(path, patterns, expected):
    assert core.in_scope(path, patterns) is expected


# --------------------------------------------------------------------- behaviour


def test_no_changes_is_clean(repo):
    core.start(repo, ["src/login"])
    report = core.check(repo)
    assert report.ok and not report.inside and not report.outside


def test_change_inside_is_fine(repo):
    core.start(repo, ["src/login"])
    (repo / "src/login/button.py").write_text("color = 'green'\n")
    (repo / "src/login/new.py").write_text("x = 1\n")
    report = core.check(repo)
    assert report.ok
    assert paths(report.inside) == ["src/login/button.py", "src/login/new.py"]


def test_change_outside_is_flagged(repo):
    core.start(repo, ["src/login"])
    (repo / "src/login/button.py").write_text("color = 'green'\n")
    (repo / "db/schema.sql").write_text("DROP TABLE users;\n")
    (repo / "secret.py").write_text("oops\n")
    (repo / "README.md").unlink()
    report = core.check(repo)
    assert not report.ok
    assert paths(report.inside) == ["src/login/button.py"]
    assert {(c.word, c.path) for c in report.outside} == {
        ("modified", "db/schema.sql"),
        ("added", "secret.py"),
        ("deleted", "README.md"),
    }


def test_ignored_files_are_not_flagged(repo):
    core.start(repo, ["src/login"])
    (repo / "debug.log").write_text("noise\n")
    assert core.check(repo).ok


def test_existing_uncommitted_work_is_not_blamed_on_the_agent(repo):
    # You already had half-finished work before the agent started.
    (repo / "db/schema.sql").write_text("-- my own edit\n")
    (repo / "notes.txt").write_text("todo\n")
    core.start(repo, ["src/login"])
    assert core.check(repo).ok


def test_undo_puts_everything_back_and_keeps_good_changes(repo):
    (repo / "notes.txt").write_text("my untracked notes\n")  # pre-existing
    core.start(repo, ["src/login"])

    (repo / "src/login/button.py").write_text("color = 'green'\n")  # wanted
    (repo / "db/schema.sql").write_text("DROP TABLE users;\n")  # unwanted edit
    (repo / "README.md").unlink()  # unwanted delete
    (repo / "tools/deep").mkdir(parents=True)
    (repo / "tools/deep/hack.py").write_text("oops\n")  # unwanted new file
    (repo / "notes.txt").write_text("agent scribbled here\n")  # unwanted, untracked

    undone = core.undo(repo)
    assert paths(undone) == ["README.md", "db/schema.sql", "notes.txt", "tools/deep/hack.py"]

    assert (repo / "src/login/button.py").read_text() == "color = 'green'\n"
    assert (repo / "db/schema.sql").read_text() == "CREATE TABLE users (id INT);\n"
    assert (repo / "README.md").read_text() == "# demo\n"
    assert (repo / "notes.txt").read_text() == "my untracked notes\n"
    assert not (repo / "tools").exists()
    assert core.check(repo).ok


def test_undo_only_some_paths(repo):
    core.start(repo, ["src/login"])
    (repo / "db/schema.sql").write_text("DROP TABLE users;\n")
    (repo / "README.md").write_text("changed\n")
    core.undo(repo, only=["db"])
    assert (repo / "db/schema.sql").read_text() == "CREATE TABLE users (id INT);\n"
    assert (repo / "README.md").read_text() == "changed\n"


def test_staging_area_is_untouched(repo):
    (repo / "README.md").write_text("staged by me\n")
    git(repo, "add", "README.md")
    before = subprocess.run(["git", "diff", "--cached"], cwd=repo, capture_output=True, text=True).stdout
    core.start(repo, ["src"])
    (repo / "db/schema.sql").write_text("x\n")
    core.check(repo)
    core.undo(repo)
    after = subprocess.run(["git", "diff", "--cached"], cwd=repo, capture_output=True, text=True).stdout
    assert before == after


def test_works_in_repo_with_no_commits(tmp_path, monkeypatch):
    git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "a.txt").write_text("a\n")
    core.start(tmp_path, ["src"])
    (tmp_path / "b.txt").write_text("b\n")
    (tmp_path / "a.txt").write_text("changed\n")
    assert paths(core.check(tmp_path).outside) == ["a.txt", "b.txt"]
    core.undo(tmp_path)
    assert (tmp_path / "a.txt").read_text() == "a\n"
    assert not (tmp_path / "b.txt").exists()


def test_stop_and_errors(repo):
    with pytest.raises(core.LeashError):
        core.check(repo)
    core.start(repo, ["src"])
    core.stop(repo)
    assert not core.is_active(repo)
    with pytest.raises(core.LeashError):
        core.stop(repo)


# --------------------------------------------------------------------------- CLI


def test_cli_check_exit_codes_and_json(repo, capsys):
    assert cli.main(["start", "src/login"]) == 0
    assert cli.main(["check"]) == 0
    (repo / "db/schema.sql").write_text("DROP TABLE users;\n")
    capsys.readouterr()
    assert cli.main(["check", "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["ok"] is False
    assert data["outside"] == [{"status": "modified", "path": "db/schema.sql"}]


def test_cli_undo_yes(repo):
    cli.main(["start", "src/login"])
    (repo / "db/schema.sql").write_text("DROP TABLE users;\n")
    assert cli.main(["undo", "--yes"]) == 0
    assert (repo / "db/schema.sql").read_text() == "CREATE TABLE users (id INT);\n"


def test_cli_start_twice_needs_force(repo):
    assert cli.main(["start", "src"]) == 0
    assert cli.main(["start", "src"]) == 2
    assert cli.main(["start", "--force", "db"]) == 0


def test_cli_run_with_misbehaving_agent(repo):
    agent = [sys.executable, "-c",
             "open('src/login/button.py','w').write('ok');"
             "open('db/schema.sql','w').write('DROP TABLE users;')"]
    code = cli.main(["run", "-a", "src/login", "--undo", "--", *agent])
    assert code == 0
    assert (repo / "src/login/button.py").read_text() == "ok"
    assert (repo / "db/schema.sql").read_text() == "CREATE TABLE users (id INT);\n"
    assert not core.is_active(repo)


def test_cli_run_leaves_leash_on_when_it_finds_problems(repo):
    agent = [sys.executable, "-c", "open('README.md','w').write('hijacked')"]
    assert cli.main(["run", "-a", "src", "--", *agent]) == 1
    assert core.is_active(repo)


def test_cli_run_good_agent(repo):
    agent = [sys.executable, "-c", "open('src/login/button.py','w').write('ok')"]
    assert cli.main(["run", "-a", "src/login", "--", *agent]) == 0
    assert not core.is_active(repo)
