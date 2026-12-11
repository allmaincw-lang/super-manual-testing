"""The fix loop's record (gap review #39): an item that came back red turns green only on a fresh run of a new build.

The ledger keeps every round per item: run, build, verdict and video. A retest that reuses the failing run or the
failing build cannot close the item. After ``max_rounds`` red rounds the item goes to Chase instead of round three.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from super_tester.stamp import GREEN, RED, ItemStamp


@dataclass
class Round:
    run_id: str | None
    build_id: str | None
    verdict: str
    video: str | None
    reasons: list[str] = field(default_factory=list)


@dataclass
class ItemHistory:
    item_id: str
    rounds: list[Round] = field(default_factory=list)
    state: str = "open"  # open, green, fix_needed, to_chase

    @property
    def red_rounds(self) -> int:
        return sum(1 for entry in self.rounds if entry.verdict == RED)


def record(history: ItemHistory, stamp: ItemStamp, *, max_rounds: int) -> ItemHistory:
    """Add a round and work out the item's state; a green that does not count is downgraded with a reason."""
    entry = Round(run_id=stamp.run_id, build_id=stamp.build_id, verdict=stamp.verdict, video=stamp.video, reasons=list(stamp.reasons))
    last_red = next((old for old in reversed(history.rounds) if old.verdict == RED), None)
    if entry.verdict == GREEN and last_red is not None:
        if entry.run_id is None or entry.run_id == last_red.run_id:
            entry.verdict, entry.reasons = "grey", ["the retest reused the failing run, not a fresh one"]
        elif entry.build_id is None or entry.build_id == last_red.build_id:
            entry.verdict, entry.reasons = "grey", ["the retest ran on the same build that failed; a fix needs a new build"]
    history.rounds.append(entry)
    if entry.verdict == GREEN:
        history.state = GREEN
    elif history.red_rounds >= max_rounds and entry.verdict == RED:
        history.state = "to_chase"
    elif entry.verdict == RED:
        history.state = "fix_needed"
    return history


def load(path: Path) -> dict[str, ItemHistory]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {item: ItemHistory(item_id=item, rounds=[Round(**entry) for entry in raw["rounds"]], state=raw["state"]) for item, raw in data.items()}


def save(path: Path, histories: dict[str, ItemHistory]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({item: asdict(history) for item, history in histories.items()}, indent=2) + "\n", encoding="utf-8")
