"""Command-line interface for Leash."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

from . import __version__, core

# ------------------------------------------------------------------------ colour

_COLOR = (sys.stdout.isatty() or bool(os.environ.get("FORCE_COLOR"))) and os.environ.get("NO_COLOR") is None


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if _COLOR else text


def green(t: str) -> str:
    return _c("32", t)


def red(t: str) -> str:
    return _c("31", t)


def yellow(t: str) -> str:
    return _c("33", t)


def dim(t: str) -> str:
    return _c("2", t)


def bold(t: str) -> str:
    return _c("1", t)


# ---------------------------------------------------------------------- printing


def _print_report(report: core.Report) -> None:
    if not report.inside and not report.outside:
        print(green("✓ No changes yet."))
        return

    if report.inside:
        print(green(f"✓ Inside the leash ({len(report.inside)})"))
        for c in report.inside:
            print(f"    {dim(c.word.ljust(8))} {c.path}")

    if report.outside:
        print(red(f"✗ Outside the leash ({len(report.outside)})"))
        for c in report.outside:
            print(f"    {dim(c.word.ljust(8))} {c.path}")
        print()
        print(yellow("The agent changed files you didn't ask it to touch."))
        print(f"Run {bold('leash undo')} to put them back.")
    else:
        print()
        print(green("All changes are inside the leash. 🐕"))


# ---------------------------------------------------------------------- commands


def cmd_start(args: argparse.Namespace) -> int:
    root = core.repo_root()
    if core.is_active(root) and not args.force:
        raise core.LeashError(
            "A leash is already on. Use `leash stop` first, or `leash start --force`."
        )
    state = core.start(root, args.paths)
    print(green("🐕 Leash is on."))
    print("The agent may only touch:")
    for p in state["allowed"]:
        print(f"    {p}")
    print()
    print(f"Let your agent work, then run {bold('leash check')}.")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    report = core.check(core.repo_root())
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_report(report)
    return 0 if report.ok else 1


def cmd_undo(args: argparse.Namespace) -> int:
    root = core.repo_root()
    report = core.check(root)
    targets = report.outside
    if args.paths:
        targets = [c for c in targets if core.in_scope(c.path, args.paths)]

    if not targets:
        print(green("✓ Nothing outside the leash to undo."))
        return 0

    print("These changes will be undone:")
    for c in targets:
        print(f"    {dim(c.word.ljust(8))} {c.path}")

    if not args.yes:
        if not sys.stdin.isatty():
            raise core.LeashError("Add --yes to undo without asking.")
        answer = input("Undo them? [y/N] ").strip().lower()
        if answer not in ("y", "yes"):
            print("Nothing changed.")
            return 1

    done = core.undo(root, args.paths or None)
    print(green(f"✓ Undid {len(done)} change(s). Changes inside the leash were kept."))
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    core.stop(core.repo_root())
    print("Leash is off.")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    command = args.command
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise core.LeashError("Give a command to run, e.g. `leash run -a src -- my-agent`.")
    if not args.allow:
        raise core.LeashError("Say what the agent may touch with --allow / -a.")

    root = core.repo_root()
    core.start(root, args.allow)
    print(dim(f"🐕 Leash on ({', '.join(core.normalize(a) for a in args.allow)}). Running: {' '.join(command)}"))
    try:
        agent_code = subprocess.call(command)
    except FileNotFoundError:
        core.stop(root)
        raise core.LeashError(f"Command not found: {command[0]}") from None

    print()
    report = core.check(root)
    _print_report(report)

    if not report.ok and args.undo:
        done = core.undo(root)
        print(green(f"✓ --undo: put back {len(done)} out-of-scope change(s)."))
        core.stop(root)
        return agent_code

    if report.ok:
        core.stop(root)
        return agent_code
    # Leave the leash on so the user can inspect, then `leash undo` or `leash stop`.
    return 1


def cmd_status(args: argparse.Namespace) -> int:
    root = core.repo_root()
    if not core.is_active(root):
        print("Leash is off.")
        return 0
    state = core.load_state(root)
    print(green("🐕 Leash is on") + dim(f" (since {state['started']})"))
    for p in state["allowed"]:
        print(f"    {p}")
    return 0


# -------------------------------------------------------------------------- main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="leash",
        description="Keep your AI coding agent on a leash: it may only change the files you allow.",
    )
    parser.add_argument("--version", action="version", version=f"leash {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="<command>")

    p = sub.add_parser("start", help="put the leash on: say which paths the agent may touch")
    p.add_argument("paths", nargs="+", help="files, folders or globs, relative to the repo root")
    p.add_argument("--force", action="store_true", help="replace a leash that is already on")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("check", help="list changes inside and outside the leash")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("undo", help="put back every change made outside the leash")
    p.add_argument("paths", nargs="*", help="only undo these paths (default: all of them)")
    p.add_argument("-y", "--yes", action="store_true", help="don't ask for confirmation")
    p.set_defaults(func=cmd_undo)

    p = sub.add_parser("stop", help="take the leash off")
    p.set_defaults(func=cmd_stop)

    p = sub.add_parser("status", help="show whether a leash is on and what it allows")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("run", help="leash a command: start, run it, then check")
    p.add_argument("-a", "--allow", action="append", default=[], metavar="PATH",
                   help="a path the agent may touch (repeat for more)")
    p.add_argument("--undo", action="store_true",
                   help="automatically undo out-of-scope changes when the command finishes")
    p.add_argument("command", nargs=argparse.REMAINDER, help="the command to run, after --")
    p.set_defaults(func=cmd_run)

    return parser


def _safe_streams() -> None:
    # Some Windows consoles can't print emoji or ✓/✗; show a placeholder instead of crashing.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _safe_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except core.LeashError as e:
        print(red(f"leash: {e}"), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
