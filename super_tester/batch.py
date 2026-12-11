"""The batch file the supervisor writes for each batch of 10 signed-off fixes.

Every expected result comes from the spec, with the spec's name and version (gap review #3), never from the fixers'
notes: the batch file has no place for them, and unknown fields are refused.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MAX_ITEMS = 10
_BATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,60}$")
_ITEM_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
_BATCH_FIELDS = {"batch_id", "build_id", "target", "written_by", "items"}
_ITEM_FIELDS = {"item_id", "title", "role", "start_page", "steps", "expected", "spec_ref", "spec_version", "recheck_page", "evidence_steps", "critical"}
_EXPECTED_FIELDS = {"text", "spec_ref", "spec_version"}


class BatchError(ValueError):
    """The batch file cannot be tested as written."""


@dataclass(frozen=True)
class Expected:
    text: str
    spec_ref: str
    spec_version: str


@dataclass(frozen=True)
class Item:
    item_id: str
    title: str
    role: str
    start_page: str
    steps: tuple[Any, ...]
    expected: tuple[Expected, ...]
    recheck_page: str
    evidence_steps: tuple[dict[str, Any], ...]
    critical: bool


@dataclass(frozen=True)
class Batch:
    batch_id: str
    build_id: str
    target: str
    written_by: str
    items: tuple[Item, ...]


def _unknown(found: dict[str, Any], allowed: set[str], where: str) -> None:
    extra = sorted(set(found) - allowed)
    if extra:
        raise BatchError(f"{where}: unknown field(s) {', '.join(extra)}; the batch file holds only what the spec says (fixers' notes stay out)")


def _text(value: Any, where: str, *, limit: int = 2000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise BatchError(f"{where} must be non-empty text")
    if len(value) > limit:
        raise BatchError(f"{where} is longer than {limit} characters")
    return value.strip()


def _expected(raw: Any, item: dict[str, Any], where: str) -> Expected:
    if isinstance(raw, str):
        raw = {"text": raw}
    if not isinstance(raw, dict):
        raise BatchError(f"{where} must be text or an object with text, spec_ref and spec_version")
    _unknown(raw, _EXPECTED_FIELDS, where)
    ref = raw.get("spec_ref", item.get("spec_ref"))
    version = raw.get("spec_version", item.get("spec_version"))
    return Expected(
        text=_text(raw.get("text"), f"{where}.text"),
        spec_ref=_text(ref, f"{where}: spec_ref (where in the spec this result comes from)", limit=300),
        spec_version=_text(version, f"{where}: spec_version (which version of the spec)", limit=100),
    )


def _item(raw: Any, position: int) -> Item:
    where = f"items[{position}]"
    if not isinstance(raw, dict):
        raise BatchError(f"{where} must be an object")
    _unknown(raw, _ITEM_FIELDS, where)
    item_id = _text(raw.get("item_id"), f"{where}.item_id", limit=41)
    if not _ITEM_ID.match(item_id):
        raise BatchError(f"{where}.item_id {item_id!r}: letters, digits, '.', '_' or '-' only")
    steps = raw.get("steps") or []
    if not isinstance(steps, list) or not steps:
        raise BatchError(f"{where}.steps: list what a person does, one action per step")
    for number, step in enumerate(steps, start=1):
        if isinstance(step, str):
            _text(step, f"{where}.steps[{number}]")
        elif not (isinstance(step, dict) and isinstance(step.get("action"), str)):
            raise BatchError(f"{where}.steps[{number}] must be text or a Hercules step with an action")
    expected = raw.get("expected") or []
    if not isinstance(expected, list) or not expected:
        raise BatchError(f"{where}.expected: give at least one expected result from the spec")
    evidence = raw.get("evidence_steps") or []
    if not isinstance(evidence, list) or not all(isinstance(step, dict) and step.get("action") for step in evidence):
        raise BatchError(f"{where}.evidence_steps must be Hercules steps (an api or sql check of the saved record)")
    start = _text(raw.get("start_page", "/"), f"{where}.start_page", limit=500)
    return Item(
        item_id=item_id,
        title=_text(raw.get("title"), f"{where}.title", limit=200),
        role=_text(raw.get("role"), f"{where}.role", limit=41),
        start_page=start,
        steps=tuple(steps),
        expected=tuple(_expected(entry, raw, f"{where}.expected[{number}]") for number, entry in enumerate(expected, start=1)),
        recheck_page=str(raw.get("recheck_page") or start),
        evidence_steps=tuple(evidence),
        critical=bool(raw.get("critical", False)),
    )


def parse(data: Any) -> Batch:
    if not isinstance(data, dict):
        raise BatchError("a batch file is one JSON object")
    _unknown(data, _BATCH_FIELDS, "batch")
    batch_id = _text(data.get("batch_id"), "batch_id", limit=61)
    if not _BATCH_ID.match(batch_id):
        raise BatchError(f"batch_id {batch_id!r}: letters, digits, '.', '_' or '-' only")
    items = data.get("items") or []
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_ITEMS:
        raise BatchError(f"a batch holds 1 to {MAX_ITEMS} items")
    parsed = tuple(_item(raw, position) for position, raw in enumerate(items))
    seen: set[str] = set()
    for item in parsed:
        if item.item_id in seen:
            raise BatchError(f"item {item.item_id} is listed twice")
        seen.add(item.item_id)
    return Batch(
        batch_id=batch_id,
        build_id=_text(data.get("build_id"), "build_id (the build the verifier signed off)", limit=200),
        target=_text(data.get("target"), "target", limit=41),
        written_by=str(data.get("written_by") or "supervisor"),
        items=parsed,
    )


def load(path: Path) -> Batch:
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise BatchError(f"{path}: not valid JSON ({exc})") from exc
