"""Before item 1: read the build ID from the running app and compare it with the batch's.

How Closer OS shows its build is not known yet, so it is a setting: a URL (relative to the target, or full) and either a
JSON key (dotted for nested values, like ``meta.build``) or a response header.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urljoin

from super_tester.settings import BuildCheck


@dataclass(frozen=True)
class BuildResult:
    ok: bool
    found: str | None
    reason: str


Fetch = Callable[[str], tuple[dict[str, str], bytes]]


def _fetch(url: str) -> tuple[dict[str, str], bytes]:
    request = urllib.request.Request(url, headers={"User-Agent": "super-tester", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 (a URL from the settings)
        return {name.lower(): value for name, value in response.headers.items()}, response.read(1_000_000)


def _dig(data: Any, key: str) -> Any:
    for part in key.split("."):
        if isinstance(data, dict) and part in data:
            data = data[part]
        else:
            return None
    return data


def check_build(check: BuildCheck, base_url: str, expected: str, *, fetch: Fetch = _fetch) -> BuildResult:
    if not check.configured:
        return BuildResult(False, None, "the build check is not set up yet (build_check.url and a json_key or header in the settings)")
    url = check.url if check.url.startswith(("http://", "https://")) else urljoin(base_url.rstrip("/") + "/", check.url.lstrip("/"))
    try:
        headers, body = fetch(url)
    except Exception as exc:  # the app is down or the URL is wrong: no item runs
        return BuildResult(False, None, f"could not read the build from {url} ({type(exc).__name__})")
    if check.header:
        found = headers.get(check.header.lower())
    else:
        try:
            found = _dig(json.loads(body.decode("utf-8")), check.json_key)
        except (ValueError, UnicodeDecodeError):
            return BuildResult(False, None, f"{url} did not answer with JSON")
    if found is None:
        return BuildResult(False, None, f"{url} has no {check.header or check.json_key}")
    found = str(found).strip()
    if found != expected.strip():
        return BuildResult(False, found, f"the running app is build {found}, but the batch was signed off on {expected}")
    return BuildResult(True, found, "the running app is the build that was signed off")
