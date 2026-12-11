"""Run a batch: the build check, then one item at a time in one headless browser with video, then the stamp.

Light on the Mac by design: one browser process at a time (never parallel), headless, no Explore swarm, a hosted model
(OpenRouter with JEV, Anthropic or OpenAI, whichever key is found) instead of a local model, telemetry off. The backup browser (WebKit) is used for an item
only when the main browser could not start; a check that fails in Chromium is a real failure and is never retried in
another browser.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence

from super_tester import evidence, fixloop
from super_tester.batch import Batch
from super_tester.buildcheck import BuildResult, check_build
from super_tester.cases import build_case, case_id
from super_tester.models import KEY_NAMES, ModelChoice, choose
from super_tester.settings import PINNED_HERCULES, Settings
from super_tester.stamp import RED, BatchStamp, ItemRun, stamp_batch

Runner = Callable[[Sequence[str], Mapping[str, str], int], tuple[int, str, str]]


def _subprocess(command: Sequence[str], env: Mapping[str, str], timeout_s: int) -> tuple[int, str, str]:
    try:
        done = subprocess.run(list(command), env=dict(env), capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return 124, "", f"timed out after {timeout_s}s"
    except FileNotFoundError:
        return 127, "", f"{command[0]} is not installed"
    return done.returncode, done.stdout, done.stderr


def model_choice(settings: Settings, env: Mapping[str, str]) -> ModelChoice | None:
    return choose(env, model=settings.reader_model, provider=settings.reader_provider)


def hercules_env(settings: Settings, base: Mapping[str, str], choice: ModelChoice) -> dict[str, str]:
    """The environment each run gets: telemetry off, the chosen hosted model, the coverage audit and strict plans on."""
    env = dict(base)
    env.update(
        {
            "HERCULES_TELEMETRY": "true" if settings.telemetry else "false",
            "HERCULES_DECIDER_BACKEND": "jev" if choice.mode == "hybrid" else "local",
            "HERCULES_EGRESS": settings.egress,
            "HERCULES_LLM_PROVIDER": choice.provider,
            "HERCULES_LLM_MODEL": choice.model,
            "HERCULES_LLM_API_KEY_ENV": choice.key_env,
            # A hosted model: the tier only sets context and picture budgets, so the Mac's memory does not shrink them.
            "HERCULES_LLM_TIER": "recommended",
            "HERCULES_PLAN_COVERAGE": "true",
            "HERCULES_PLAN_STRICT": "true",
        }
    )
    if choice.mode == "hybrid":
        env["HERCULES_DECIDER_TRANSPORT"] = "openrouter"
    if not settings.telemetry:
        env["DO_NOT_TRACK"] = "1"
    return env


def run_command(case_path: Path, project: Path, settings: Settings, choice: ModelChoice, hercules: str = "hercules") -> list[str]:
    command = [hercules, "run", str(case_path), "--project", str(project), "--mode", choice.mode, "--egress", settings.egress]
    if choice.mode == "hybrid":
        command += ["--jev-key-env", choice.key_env]
    command += ["--strict", "--json"]
    if not settings.telemetry:
        command.append("--no-telemetry")
    return command


def preflight(settings: Settings, batch: Batch, env: Mapping[str, str], run: Runner = _subprocess, hercules: str = "hercules") -> list[str]:
    """What stops the batch before any browser starts. An empty list means it can go."""
    problems = []
    code, out, err = run([hercules, "version"], env, 60)
    if code != 0:
        problems.append(f"Hercules is not installed or does not start ({(err or out).strip()[:200]})")
    elif PINNED_HERCULES not in out:
        problems.append(f"Hercules {out.strip()} is installed; the tester is pinned to {PINNED_HERCULES}")
    try:
        choice = model_choice(settings, env)
    except ValueError as exc:
        problems.append(str(exc))
    else:
        if choice is None:
            problems.append(f"no model key found: put one of {', '.join(KEY_NAMES.values())} in a .env file or the shell")
    if batch.target not in settings.targets:
        problems.append(f"the batch's target {batch.target!r} is not in the settings")
    else:
        target = settings.targets[batch.target]
        if not target.base_url:
            problems.append(f"targets.{target.name}.base_url is empty")
        if not target.login_steps:
            problems.append(f"targets.{target.name}.login_steps is empty: write how a person signs in")
    for item in batch.items:
        role = settings.roles.get(item.role)
        if role is None:
            problems.append(f"item {item.item_id}: no role named {item.role!r} in the settings")
            continue
        for name in (role.username_env, role.password_env):
            if not env.get(name):
                problems.append(f"item {item.item_id}: the environment variable {name} is not set (role {role.name})")
    return sorted(set(problems), key=problems.index)


def _result(stdout: str) -> dict | None:
    text = stdout.strip()
    if not text:
        return None
    try:
        found = json.loads(text)
    except ValueError:
        start = text.find("{")
        try:
            found = json.loads(text[start:]) if start >= 0 else None
        except ValueError:
            return None
    return found if isinstance(found, dict) else None


def browser_did_not_start(code: int, result: dict | None, stderr: str) -> bool:
    """The main browser could not start (not a failed check): the one case the backup browser is for."""
    words = ("executable doesn't exist", "browsertype.launch", "failed to launch", "browser could not start", "browser closed", "install the browser")
    text = (stderr or "").lower()
    if result:
        failure = result.get("failure") or {}
        text += " " + json.dumps(failure).lower()
        if result.get("steps") and any(step.get("status") == "passed" for step in result["steps"]):
            return False
    return code in (1, 2) and any(word in text for word in words)


@dataclass
class BatchOutcome:
    build: BuildResult
    stamp: BatchStamp | None
    problems: list[str]
    folder: Path


def run_batch(
    batch: Batch,
    settings: Settings,
    project: Path,
    *,
    env: Mapping[str, str] | None = None,
    run: Runner = _subprocess,
    fetch: Callable | None = None,
    hercules: str = "hercules",
    keep_raw_runs: bool = False,
) -> BatchOutcome:
    base_env = dict(os.environ if env is None else env)
    folder = project / settings.evidence_dir / batch.batch_id
    problems = preflight(settings, batch, base_env, run, hercules)
    target = settings.targets.get(batch.target)
    if problems or target is None:
        return BatchOutcome(BuildResult(False, None, "not checked"), None, problems, folder)
    kwargs = {"fetch": fetch} if fetch else {}
    build = check_build(settings.build_check, target.base_url, batch.build_id, **kwargs)
    if not build.ok:
        return BatchOutcome(build, None, [build.reason], folder)
    choice = model_choice(settings, base_env)
    assert choice is not None  # preflight made sure
    env_for_runs = hercules_env(settings, base_env, choice)
    cases_dir = project / ".hercules" / "cases" / "super-tester" / batch.batch_id
    cases_dir.mkdir(parents=True, exist_ok=True)
    runs_root = project / ".hercules" / "runs"
    item_runs: list[ItemRun] = []
    for item in batch.items:  # one at a time, never in parallel
        role = settings.role(item.role)
        outcome: ItemRun | None = None
        for browser in (settings.browser_main, settings.browser_backup):
            path = cases_dir / f"{case_id(batch, item)}.json"
            path.write_text(json.dumps(build_case(batch, item, settings, browser=browser), indent=2) + "\n", encoding="utf-8")
            code, out, err = run(run_command(path, project, settings, choice, hercules), env_for_runs, settings.item_timeout_s + 300)
            result = _result(out)
            run_id = (result or {}).get("run_id")
            outcome = ItemRun(
                item_id=item.item_id,
                run_id=run_id,
                run_dir=runs_root / run_id if run_id else None,
                exit_code=code,
                browser=browser,
                build_id=build.found,
                role_confirmed=role.confirmed,
                target_confirmed=target.confirmed,
                started=True,
                finished=result is not None,
                note="" if result is not None else f"Hercules gave no result (exit {code}): {(err or '').strip()[-300:]}",
            )
            if browser == settings.browser_backup or not browser_did_not_start(code, result, err):
                break
        assert outcome is not None
        item_runs.append(outcome)
    after = check_build(settings.build_check, target.base_url, batch.build_id, **kwargs)
    if not after.ok:  # the app was redeployed during the batch: no item can be stamped green
        item_runs = [ItemRun(**{**run_.__dict__, "build_id": after.found or "changed during the batch"}) for run_ in item_runs]
        problems.append(f"after the last item: {after.reason}")
    stamp = stamp_batch(batch.batch_id, batch.build_id, [item.item_id for item in batch.items], item_runs)
    ledger_path = folder / "fix-loop.json"
    histories = fixloop.load(ledger_path)
    by_id = {run_.item_id: run_ for run_ in item_runs}
    for item_stamp in stamp.items:
        history = fixloop.record(histories.get(item_stamp.item_id) or fixloop.ItemHistory(item_stamp.item_id), item_stamp, max_rounds=settings.max_fix_rounds)
        histories[item_stamp.item_id] = history
        latest = history.rounds[-1]
        if latest.verdict != item_stamp.verdict:
            item_stamp.verdict, item_stamp.reasons = latest.verdict, latest.reasons
        item_run = by_id.get(item_stamp.item_id)
        copied = evidence.keep(item_stamp, item_run.run_dir if item_run else None, folder / item_stamp.item_id / (item_stamp.run_id or "no-run"))
        if copied and item_run and item_run.run_dir and not keep_raw_runs and item_stamp.verdict != RED:
            evidence.drop_raw(item_run.run_dir, runs_root)
    fixloop.save(ledger_path, histories)
    stamp = _recount(stamp)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "stamp.json").write_text(stamp.to_json(), encoding="utf-8")
    return BatchOutcome(build, stamp, problems, folder)


def _recount(stamp: BatchStamp) -> BatchStamp:
    """The batch counts again after the fix loop may have turned a green into a grey."""
    stamp.green = sum(1 for item in stamp.items if item.verdict == "green")
    stamp.grey = sum(1 for item in stamp.items if item.verdict == "grey")
    stamp.red = sum(1 for item in stamp.items if item.verdict == RED)
    complete = stamp.started == stamp.finished == stamp.required > 0
    stamp.verdict = RED if stamp.red else "green" if complete and stamp.green == stamp.required else "grey"
    return stamp


def which_hercules() -> str:
    return shutil.which("hercules") or "hercules"
