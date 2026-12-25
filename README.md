# 🐕 Leash

**Keep your AI coding agent on a leash.** It may only change the files you allow.

[![tests](https://github.com/TharunGunapati/leash/actions/workflows/tests.yml/badge.svg)](https://github.com/TharunGunapati/leash/actions/workflows/tests.yml)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

![Leash catching an AI agent that edited files outside its task, then undoing them](assets/demo.gif)

You ask your AI assistant to fix the login button.
It fixes the button… and also quietly edits your database schema, deletes a config file and adds a "helper" you never asked for.
Your app breaks, and you have no idea why.

Leash stops that. You say what the agent is allowed to touch. Leash watches what it actually changed, flags anything outside the leash, and puts it back with one command.

```
$ leash start src/login
🐕 Leash is on.
The agent may only touch:
    src/login

# ... your agent works ...

$ leash check
✓ Inside the leash (1)
    modified src/login/button.py
✗ Outside the leash (2)
    modified db/schema.sql
    added    surprise.py

The agent changed files you didn't ask it to touch.
Run leash undo to put them back.

$ leash undo --yes
✓ Undid 2 change(s). Changes inside the leash were kept.
```

Works with **any** agent: Claude Code, Copilot, Cursor, Aider, Codex, Gemini CLI, or a script you wrote yourself. If it changes files in a git repo, Leash can watch it.

## Install

```bash
pip install git+https://github.com/TharunGunapati/leash
```

Needs Python 3.10+ and git 2.23+. No other dependencies.

## Use it

### The simple way: wrap your agent

```bash
leash run --allow src/login --allow tests/test_login.py -- claude -p "fix the login button"
```

Leash puts the leash on, runs the command, then shows you what changed. Add `--undo` to put back anything outside the leash automatically:

```bash
leash run -a src/login --undo -- aider --message "fix the login button"
```

### Step by step

| Command | What it does |
| --- | --- |
| `leash start <paths...>` | Put the leash on. Paths can be files, folders or globs (`src/**/*.py`, `*.md`). |
| `leash check` | List changes inside and outside the leash. Exits with `1` if anything is outside. |
| `leash check --json` | The same, for scripts and CI. |
| `leash undo` | Put back every change made outside the leash. Asks first; `--yes` skips the question. |
| `leash undo db/` | Only undo some of them. |
| `leash status` | Is a leash on, and what does it allow? |
| `leash stop` | Take the leash off. |

Paths are relative to the root of your repo.

## How it works

When you run `leash start`, Leash takes a snapshot of your whole working folder, including files you haven't committed yet, and stores it inside git as a tree object. Then `leash check` takes a second snapshot and compares the two.

That means:

- **Your own unfinished work is safe.** Anything that was already changed before the leash went on isn't blamed on the agent, and `undo` puts it back exactly as you left it.
- **Nothing is committed, staged or stashed.** Leash never touches your branches, commits or staging area.
- **Ignored files are ignored.** Anything in `.gitignore` (build output, logs, `node_modules`) is left alone.

## Roadmap

- [ ] Live mode: warn the moment the agent touches a file outside the leash
- [ ] Hooks for Claude Code and other agents, so a change outside the leash is blocked before it happens
- [ ] `.leash` file in the repo for rules that are always on (e.g. never touch `migrations/`)
- [ ] Deny-lists as well as allow-lists
- [ ] GitHub Action: fail a PR from an agent if it touched files outside its task

Ideas and pull requests are very welcome.

## License

MIT
