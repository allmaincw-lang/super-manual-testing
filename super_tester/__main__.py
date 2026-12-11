"""``python -m super_tester``: check the settings, write a batch's cases, or run a batch and stamp it.

    python -m super_tester check   --settings super-tester.toml --batch batch.json
    python -m super_tester cases   --settings super-tester.toml --batch batch.json
    python -m super_tester run     --settings super-tester.toml --batch batch.json

Exit codes for ``run``: 0 the batch is green, 1 something is red, 3 grey (not proven), 2 it could not start.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from super_tester import batch as batch_file
from super_tester import envfile
from super_tester import settings as settings_file
from super_tester.cases import write_cases
from super_tester.runner import model_choice, preflight, run_batch, which_hercules


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m super_tester", description="The super manual tester: the third check on each batch of fixes.")
    parser.add_argument("command", choices=("check", "cases", "run"))
    parser.add_argument("--settings", type=Path, default=Path("super-tester.toml"))
    parser.add_argument("--batch", type=Path, required=True)
    parser.add_argument("--project", type=Path, default=Path("."), help="the Hercules project folder (default: here)")
    parser.add_argument("--env-file", type=Path, default=None, help="the .env file with the key, model, addresses and logins (default: .env in the repository root, then the project folder)")
    parser.add_argument("--keep-raw-runs", action="store_true", help="keep each green or grey item's full run folder too")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    project = args.project.resolve()
    if args.env_file is not None and not args.env_file.is_file():
        print(f"cannot start: {args.env_file} not found", file=sys.stderr)
        return 2
    env_paths = envfile.find_all(args.env_file, project)
    env = envfile.merged(env_paths)
    for path in env_paths:
        print(f"read {path}", file=sys.stderr)
    if not env_paths:
        print("no .env file found; using the shell's environment", file=sys.stderr)
    try:
        settings = settings_file.load(args.settings, env)
        batch = batch_file.load(args.batch)
    except (settings_file.SettingsError, batch_file.BatchError) as exc:
        print(f"cannot start: {exc}", file=sys.stderr)
        return 2
    if args.command == "cases":
        for path in write_cases(batch, settings, project / ".hercules" / "cases" / "super-tester" / batch.batch_id):
            print(path)
        return 0
    try:
        choice = model_choice(settings, env)
    except ValueError:
        choice = None
    if choice is not None:
        print(f"model: {choice.model} via {choice.provider} ({choice.why}; {choice.mode} mode)", file=sys.stderr)
    if args.command == "check":
        problems = preflight(settings, batch, env, hercules=which_hercules())
        for problem in problems:
            print(f"- {problem}")
        print("ready to run" if not problems else f"{len(problems)} thing(s) to fix before the first run")
        return 0 if not problems else 2
    outcome = run_batch(batch, settings, project, env=env, hercules=which_hercules(), keep_raw_runs=args.keep_raw_runs)
    if outcome.stamp is None:
        for problem in outcome.problems:
            print(f"- {problem}", file=sys.stderr)
        return 2
    stamp = outcome.stamp
    print(f"batch {stamp.batch_id} on build {stamp.build_id}: {stamp.verdict.upper()}")
    print(f"required {stamp.required}, started {stamp.started}, finished {stamp.finished}, green {stamp.green}, grey {stamp.grey}, red {stamp.red}")
    for item in stamp.items:
        why = f" ({'; '.join(item.reasons)})" if item.reasons else ""
        print(f"- {item.item_id}: {item.verdict}{why}")
    for problem in outcome.problems:
        print(f"! {problem}")
    print(f"proof and stamp: {outcome.folder}")
    return {"green": 0, "red": 1}.get(stamp.verdict, 3)


if __name__ == "__main__":
    raise SystemExit(main())
