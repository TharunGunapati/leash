"""Record a scripted, real run of Leash as an asciinema cast (v2).

Every command really runs; only the typing is simulated. `my-agent` is a
stand-in for an AI coding agent that does a little more than it was asked.

Usage:
    python scripts/make_demo_cast.py demo.cast
    agg --font-size 20 --theme github-dark demo.cast assets/demo.gif
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

COLS, ROWS = 74, 24
PROMPT = "\x1b[1;36m~/my-app\x1b[0m \x1b[1;35m$\x1b[0m "

events = []
t = 0.0


def emit(text, delay=0.0):
    global t
    t += delay
    events.append([round(t, 3), "o", text.replace("\n", "\r\n")])


def pause(seconds):
    global t
    t += seconds


def type_cmd(cmd):
    emit(PROMPT, 0.3)
    pause(0.5)
    for ch in cmd:
        emit(ch, 0.045)
    pause(0.35)
    emit("\n")


def run(cmd, cwd, env, line_delay=0.0):
    out = subprocess.run(cmd, cwd=cwd, env=env, shell=True, capture_output=True, text=True)
    text = out.stdout + out.stderr
    pause(0.25)
    for line in text.splitlines(keepends=True):
        emit(line, line_delay)


def main(out_path):
    work = Path(tempfile.mkdtemp())
    repo = work / "my-app"
    bin_dir = work / "bin"
    (repo / "src/login").mkdir(parents=True)
    (repo / "db").mkdir()
    bin_dir.mkdir()

    (repo / "src/login/button.py").write_text("COLOR = 'blue'\n")
    (repo / "db/schema.sql").write_text("CREATE TABLE users (id INT, email TEXT);\n")
    (repo / "README.md").write_text("# my-app\n")

    # A stand-in for an AI coding agent that does a bit more than it was asked.
    agent = bin_dir / "my-agent"
    agent.write_text(textwrap.dedent("""\
        #!/usr/bin/env python3
        import os, sys
        print("\\U0001F916 Task: " + " ".join(sys.argv[1:]))
        open("src/login/button.py", "w").write("COLOR = 'green'\\n")
        print("   edited   src/login/button.py")
        open("db/schema.sql", "w").write("CREATE TABLE users (id INT);\\n")
        print("   edited   db/schema.sql        (tidied up while I was here)")
        os.makedirs("utils", exist_ok=True)
        open("utils/helpers.py", "w").write("def helper(): ...\\n")
        print("   created  utils/helpers.py")
        print("Done!")
    """))
    agent.chmod(0o755)

    env = {**os.environ, "FORCE_COLOR": "1", "PATH": f"{bin_dir}:{os.environ['PATH']}",
           "GIT_AUTHOR_NAME": "dev", "GIT_AUTHOR_EMAIL": "dev@example.com",
           "GIT_COMMITTER_NAME": "dev", "GIT_COMMITTER_EMAIL": "dev@example.com"}
    for c in ("git init -q", "git add .", "git commit -qm init"):
        subprocess.run(c, cwd=repo, env=env, shell=True, check=True)

    emit("\x1b[2m# Only let the AI touch the login page\x1b[0m\n", 0.2)
    type_cmd("leash start src/login")
    run("leash start src/login", repo, env, 0.05)
    pause(1.2)

    type_cmd('my-agent "make the login button green"')
    run('my-agent "make the login button green"', repo, env, 0.45)
    pause(1.2)

    type_cmd("leash check")
    run("leash check", repo, env, 0.06)
    pause(2.8)

    type_cmd("leash undo --yes")
    run("leash undo --yes", repo, env, 0.06)
    pause(1.0)

    type_cmd("leash check")
    run("leash check", repo, env, 0.06)
    pause(1.0)
    emit(PROMPT, 0.3)
    pause(3.5)
    emit("")  # hold the last frame

    header = {"version": 2, "width": COLS, "height": ROWS,
              "env": {"TERM": "xterm-256color", "SHELL": "/bin/bash"}}
    with open(out_path, "w") as f:
        f.write(json.dumps(header) + "\n")
        for e in events:
            f.write(json.dumps(e) + "\n")
    shutil.rmtree(work)
    print(f"{out_path}: {len(events)} events, {t:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1])
