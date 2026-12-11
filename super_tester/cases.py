"""Turn each batch item into a Hercules case that tests it the way a person would.

Each case: signs in as the item's role through the login page and proves it (gap review #30: the role is shown, not
assumed), opens the start page, does the item's steps, checks every expected result from the spec, then opens the page
again and checks them all a second time, so a change that only looks saved is caught (#4). Records the test creates
can carry the batch tag ``{{tag}}``, unique per run (#6). An item can add API or SQL checks of the saved record (#7).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from super_tester.batch import Batch, Item
from super_tester.settings import Settings

RECHECK_NOTE = "after opening the page again"


def case_id(batch: Batch, item: Item) -> str:
    raw = f"st-{batch.batch_id}-{item.item_id}".lower()
    return re.sub(r"[^a-z0-9._-]+", "-", raw)[:100].strip("-")


def _verify(text: str) -> dict[str, Any]:
    return {"action": "verify", "expected": text}


def _step(raw: Any) -> dict[str, Any]:
    return {"action": raw} if isinstance(raw, str) else dict(raw)


def build_case(batch: Batch, item: Item, settings: Settings, *, browser: str | None = None) -> dict[str, Any]:
    target = settings.target(batch.target)
    role = settings.role(item.role)
    if role.target != target.name:
        raise ValueError(f"item {item.item_id}: role {role.name} signs in to {role.target}, not {target.name}")
    steps: list[dict[str, Any]] = [{"action": f'Open "{target.login_path}"'}]
    steps += [{"action": line} for line in target.login_steps]
    if role.signed_in_check:
        steps.append(_verify(role.signed_in_check))
    steps.append({"action": f'Open "{item.start_page}"'})
    steps += [_step(raw) for raw in item.steps]
    steps += [_verify(expected.text) for expected in item.expected]
    steps += [_step(raw) for raw in item.evidence_steps]
    steps.append({"action": f'Open "{item.recheck_page}"'})
    steps += [_verify(expected.text) for expected in item.expected]
    sources = "; ".join(sorted({f"{expected.spec_ref} ({expected.spec_version})" for expected in item.expected}))
    return {
        "id": case_id(batch, item),
        "title": f"[{batch.batch_id}] {item.item_id}: {item.title}"[:300],
        "description": f"Super manual tester, batch {batch.batch_id}, build {batch.build_id}. Expected results from: {sources}.",
        "priority": "critical" if item.critical else "high",
        "tags": ["super-tester", batch.batch_id, item.item_id, f"role:{role.name}"],
        "environment": {
            "base_url": target.base_url,
            "viewport": settings.viewport,
            "browser": browser or settings.browser_main,
            "browser_options": {"headless": settings.headless, "record_video": settings.video},
        },
        "test_data": {
            "username": {"secret": role.username_env},
            "password": {"secret": role.password_env},
            "tag": f"{batch.batch_id}-{{{{run_id}}}}",
        },
        "steps": steps,
        "timeout_s": settings.item_timeout_s,
        "source": {"agent": "super-tester"},
    }


def write_cases(batch: Batch, settings: Settings, folder: Path, *, browser: str | None = None) -> list[Path]:
    """Write one case per item into ``folder`` (normally ``.hercules/cases/super-tester/<batch>``)."""
    folder.mkdir(parents=True, exist_ok=True)
    written = []
    for item in batch.items:
        path = folder / f"{case_id(batch, item)}.json"
        path.write_text(json.dumps(build_case(batch, item, settings, browser=browser), indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written
