"""Keep only the proof each item needs, in a folder that is safe to share (gap review #27).

Kept for every item: the video, the final screenshot, run.json and plan.json. Kept for a red item as well: the page's
console and network logs (Hercules redacts secrets and auth headers in them). Nothing else is copied, so a raw trace or
other run files never end up in what gets passed around. The raw run folder is removed afterwards unless the settings
keep it.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from super_tester.stamp import RED, ItemStamp

ALWAYS = ("run.json", "plan.json")
RED_ONLY = ("console.jsonl", "network.jsonl")


def keep(stamp: ItemStamp, run_dir: Path | None, dest: Path) -> list[Path]:
    """Copy the item's proof into ``dest``; returns what was copied."""
    if run_dir is None or not run_dir.is_dir():
        return []
    dest.mkdir(parents=True, exist_ok=True)
    wanted = [run_dir / name for name in ALWAYS]
    if stamp.video:
        wanted.append(Path(stamp.video))
    if stamp.screenshot:
        wanted.append(Path(stamp.screenshot))
    if stamp.verdict == RED:
        wanted += [found for name in RED_ONLY for found in run_dir.rglob(name)]
    copied = []
    for source in wanted:
        if source.is_file() and run_dir in source.resolve().parents:
            target = dest / ("final-screenshot" + source.suffix if stamp.screenshot and source == Path(stamp.screenshot) else source.name)
            shutil.copy2(source, target)
            copied.append(target)
    return copied


def drop_raw(run_dir: Path, runs_root: Path) -> bool:
    """Remove a raw run folder, only when it really is a folder under ``runs_root``."""
    try:
        resolved, root = run_dir.resolve(), runs_root.resolve()
    except OSError:
        return False
    if resolved.parent != root or not resolved.is_dir():
        return False
    shutil.rmtree(resolved)
    return True
