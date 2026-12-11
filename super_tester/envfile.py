"""Find and read .env files on the Mac by itself, so the keys, model, addresses and logins never have to be typed.

Every .env file found is read; for each variable the first place that has it wins, in this order:
1. the shell's own environment
2. the file given with ``--env-file``, or named by ``SUPER_TESTER_ENV_FILE``
3. ``.env`` and ``.env.local`` in the repository root (the folder that holds ``super_tester``)
4. the same in the project folder given with ``--project`` and in the folder the command runs from
5. the same in each folder above the repository, up to the home folder
6. the same in a Closer OS project folder next to the repository (a sibling folder whose name holds "closer")
7. ``~/.env``

Only the files' paths and the names of variables are ever printed, never a value.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")

# The test login the settings' admin role needs. Each role you add names its own USER and PASSWORD variables.
EXPECTED = (
    "SUPER_TESTER_ADMIN_USER",
    "SUPER_TESTER_ADMIN_PASSWORD",
)
# One model key is enough (see models.py); the first one found is used.
MODEL_KEYS = ("OPENROUTER_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")
OPTIONAL = (
    "SUPER_TESTER_CLOSER_OS_URL",
    "SUPER_TESTER_CRM_URL",
    "SUPER_TESTER_PROVIDER",
    "SUPER_TESTER_READER_MODEL",
    "SUPER_TESTER_CONFIRMED",
    "SUPER_TESTER_BUILD_URL",
    "SUPER_TESTER_BUILD_JSON_KEY",
    "SUPER_TESTER_BUILD_HEADER",
)


def parse(text: str) -> dict[str, str]:
    """The variables in a .env file: NAME=value lines, with # comments, optional quotes and an optional ``export``."""
    found: dict[str, str] = {}
    for raw in text.splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        match = _LINE.match(raw)
        if not match:
            continue
        name, value = match.group(1), match.group(2).strip()
        if value[:1] in ("'", '"'):
            quote = value[0]
            end = value.find(quote, 1)
            value = value[1:end] if end > 0 else value[1:]
            if quote == '"':
                value = value.replace("\\n", "\n")
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
        found[name] = value
    return found


NAMES = (".env", ".env.local")


def _candidates(project: Path, cwd: Path, home: Path) -> list[Path]:
    folders: list[Path] = [REPO_ROOT, project, cwd]
    parent = REPO_ROOT.parent
    while parent != parent.parent:
        folders.append(parent)
        if parent == home:
            break
        parent = parent.parent
    try:
        siblings = sorted(folder for folder in REPO_ROOT.parent.iterdir() if folder.is_dir() and "closer" in folder.name.lower() and folder != REPO_ROOT)
    except OSError:
        siblings = []
    folders += siblings
    folders.append(home)
    paths: list[Path] = []
    for folder in folders:
        for name in NAMES:
            path = folder / name
            if path not in paths:
                paths.append(path)
    return paths


def find_all(explicit: Path | None, project: Path, env: Mapping[str, str] | None = None, cwd: Path | None = None, home: Path | None = None) -> list[Path]:
    """Every .env file to read, first wins. With ``--env-file`` (or ``SUPER_TESTER_ENV_FILE``) that file comes first."""
    env = os.environ if env is None else env
    found: list[Path] = []
    named = explicit or (Path(env["SUPER_TESTER_ENV_FILE"]).expanduser() if env.get("SUPER_TESTER_ENV_FILE") else None)
    if named is not None and named.is_file():
        found.append(named)
    for path in _candidates(project, cwd or Path.cwd(), home or Path.home()):
        try:
            if path.is_file() and path.resolve() not in {item.resolve() for item in found}:
                found.append(path)
        except OSError:
            continue
    return found


def find(explicit: Path | None, project: Path, env: Mapping[str, str] | None = None, cwd: Path | None = None) -> Path | None:
    """The first .env file to read, or None."""
    paths = find_all(explicit, project, env, cwd)
    return paths[0] if paths else None


def merged(paths: Path | list[Path] | None, env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The shell's environment with each file's variables added where nothing earlier has them."""
    base = dict(os.environ if env is None else env)
    for path in [paths] if isinstance(paths, Path) else (paths or []):
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for name, value in parse(text).items():
            if not base.get(name):
                base[name] = value
    return base


def missing(env: Mapping[str, str], names: tuple[str, ...] = EXPECTED) -> list[str]:
    return [name for name in names if not env.get(name)]
