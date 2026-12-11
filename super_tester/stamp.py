"""The stamp: green (triple green), grey (not proven either way) or red (broken), per item and for the batch.

Green needs all of these, read from the run's own files, not from what anyone says about it:
- the run passed, and every planned check passed (none unverified or not run; #13, #38 in the engine)
- the plan's coverage audit ran and left no open gap (#13, #32)
- the build the run tested is the build the batch was signed off on
- the role and the target are confirmed in the settings, and the sign-in check passed (#30)
- the video and the plan file exist and can be read back (#44)

The batch counts required, started, finished, green, grey and red separately (#11, #15): a batch is green only when
every required item started, finished and is green. An item that never ran is listed by name.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

GREEN, GREY, RED = "green", "grey", "red"


@dataclass(frozen=True)
class ItemRun:
    """What the runner knows about one item's run."""

    item_id: str
    run_id: str | None
    run_dir: Path | None
    exit_code: int | None
    browser: str
    build_id: str | None
    role_confirmed: bool
    target_confirmed: bool
    started: bool = True
    finished: bool = True
    note: str = ""


@dataclass
class ItemStamp:
    item_id: str
    verdict: str
    reasons: list[str] = field(default_factory=list)
    run_id: str | None = None
    browser: str = ""
    build_id: str | None = None
    video: str | None = None
    screenshot: str | None = None
    failed_check: str | None = None


@dataclass
class BatchStamp:
    batch_id: str
    build_id: str
    verdict: str
    required: int
    started: int
    finished: int
    green: int
    grey: int
    red: int
    not_run: list[str]
    items: list[ItemStamp]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2) + "\n"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _readable_file(path: Path | None) -> bool:
    if path is None or not path.is_file() or path.stat().st_size == 0:
        return False
    try:
        with path.open("rb") as handle:
            return bool(handle.read(16))
    except OSError:
        return False


def _last_screenshot(run_dir: Path) -> Path | None:
    shots = sorted((p for p in run_dir.rglob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.is_file()), key=lambda p: (p.stat().st_mtime, str(p)))
    return shots[-1] if shots else None


def _first_failure(result: dict[str, Any]) -> str | None:
    for step in result.get("steps") or []:
        if step.get("status") in ("failed", "error", "blocked", "unverified"):
            what = step.get("expected") or step.get("action")
            return f"step {step.get('index')}: {what} ({step.get('status')}; saw: {step.get('actual') or 'nothing'})"
    failure = result.get("failure") or {}
    return failure.get("message") or failure.get("reason")


def stamp_item(run: ItemRun, expected_build: str) -> ItemStamp:
    stamp = ItemStamp(item_id=run.item_id, verdict=GREY, run_id=run.run_id, browser=run.browser, build_id=run.build_id)
    if not run.started or not run.finished or run.run_dir is None:
        stamp.reasons.append(run.note or "the item did not run to the end")
        return stamp
    result = _read_json(run.run_dir / "run.json")
    plan = _read_json(run.run_dir / "plan.json")
    if not isinstance(result, dict):
        stamp.reasons.append("run.json is missing or cannot be read")
        return stamp
    status = result.get("status")
    evidence = result.get("evidence") or {}
    video = run.run_dir / evidence["video"] if evidence.get("video") else None
    stamp.video = str(video) if video else None
    shot = _last_screenshot(run.run_dir)
    stamp.screenshot = str(shot) if shot else None
    if status in ("failed",) or any(step.get("status") == "failed" for step in result.get("steps") or []):
        stamp.verdict = RED
        stamp.failed_check = _first_failure(result)
        stamp.reasons.append("a check failed")
        if not _readable_file(video):
            stamp.reasons.append("no readable video of the failure")
        return stamp
    reasons = stamp.reasons
    if status != "passed":
        reasons.append(f"the run ended as {status or 'unknown'}" + (f": {_first_failure(result)}" if _first_failure(result) else ""))
    if run.build_id is None or run.build_id != expected_build:
        reasons.append(f"tested build {run.build_id or 'unknown'}, signed off on {expected_build}")
    if not run.role_confirmed:
        reasons.append("the role's login is not confirmed in the settings yet")
    if not run.target_confirmed:
        reasons.append("the target address is not confirmed in the settings yet")
    if not _readable_file(video):
        reasons.append("the video is missing or cannot be read")
    if not isinstance(plan, dict):
        reasons.append("plan.json is missing or cannot be read")
    else:
        results = plan.get("results") or []
        open_checks = [r for r in results if r.get("status") != "passed"]
        if open_checks:
            first = open_checks[0]
            reasons.append(f"{len(open_checks)} planned check(s) not passed, first: {first.get('text')} ({first.get('status')}: {first.get('actual')})")
        if not results:
            reasons.append("the plan recorded no check results")
        coverage = plan.get("coverage") or {}
        if not coverage.get("checked"):
            reasons.append("the plan's coverage audit did not run" + (f" ({coverage.get('note')})" if coverage.get("note") else ""))
        open_gaps = [gap for gap in coverage.get("gaps") or [] if not gap.get("repaired")]
        if open_gaps:
            reasons.append("the coverage audit left step(s) " + ", ".join(str(gap.get("step")) for gap in open_gaps) + " uncovered")
    if not reasons:
        stamp.verdict = GREEN
    return stamp


def stamp_batch(batch_id: str, build_id: str, required: list[str], runs: list[ItemRun]) -> BatchStamp:
    by_item = {run.item_id: run for run in runs}
    items = [stamp_item(by_item[item], build_id) if item in by_item else ItemStamp(item_id=item, verdict=GREY, reasons=["the item was never started"]) for item in required]
    started = sum(1 for item in required if item in by_item and by_item[item].started)
    finished = sum(1 for item in required if item in by_item and by_item[item].finished)
    counts = {verdict: sum(1 for stamp in items if stamp.verdict == verdict) for verdict in (GREEN, GREY, RED)}
    complete = started == finished == len(required) and len(required) > 0
    verdict = RED if counts[RED] else GREEN if complete and counts[GREEN] == len(required) else GREY
    return BatchStamp(
        batch_id=batch_id,
        build_id=build_id,
        verdict=verdict,
        required=len(required),
        started=started,
        finished=finished,
        green=counts[GREEN],
        grey=counts[GREY],
        red=counts[RED],
        not_run=[item for item in required if item not in by_item or not by_item[item].started],
        items=items,
    )
