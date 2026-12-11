"""The tester's settings (``super-tester.toml``): targets, roles, the build check, JEV and the browser.

Secrets never live in the settings: a role names the environment variables that hold its login, and JEV names the
environment variable that holds the OpenRouter key.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

PINNED_HERCULES = "2.0.3"
_ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]*$")
_NAME = re.compile(r"^[a-z][a-z0-9_-]{0,40}$")


class SettingsError(ValueError):
    """The settings file is missing something or holds something it must not."""


@dataclass(frozen=True)
class Target:
    name: str
    base_url: str
    confirmed: bool
    login_path: str
    login_steps: tuple[str, ...]
    note: str = ""


@dataclass(frozen=True)
class Role:
    name: str
    target: str
    username_env: str
    password_env: str
    signed_in_check: str
    confirmed: bool


@dataclass(frozen=True)
class BuildCheck:
    url: str = ""
    json_key: str = ""
    header: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.url) and bool(self.json_key or self.header)


@dataclass(frozen=True)
class Settings:
    hercules_version: str
    targets: dict[str, Target]
    roles: dict[str, Role]
    build_check: BuildCheck
    jev_key_env: str
    reader_provider: str
    reader_model: str
    reader_key_env: str
    egress: str
    browser_main: str
    browser_backup: str
    headless: bool
    video: bool
    viewport: str
    parallel_runs: int
    explore: bool
    telemetry: bool
    item_timeout_s: int
    max_fix_rounds: int
    evidence_dir: str
    extra: dict[str, Any] = field(default_factory=dict)

    def role(self, name: str) -> Role:
        if name not in self.roles:
            raise SettingsError(f"no role named {name!r} in the settings (known: {', '.join(sorted(self.roles)) or 'none'})")
        return self.roles[name]

    def target(self, name: str) -> Target:
        if name not in self.targets:
            raise SettingsError(f"no target named {name!r} in the settings (known: {', '.join(sorted(self.targets)) or 'none'})")
        return self.targets[name]


def _env_name(value: Any, where: str) -> str:
    text = str(value or "")
    if not _ENV_NAME.match(text):
        raise SettingsError(f"{where} must be the NAME of an environment variable (like OPENROUTER_API_KEY), never the value itself")
    return text


def _looks_secret(value: str) -> bool:
    return bool(re.match(r"^(sk-|sk_|or-|pk_|ghp_|eyJ)", value)) or (len(value) >= 32 and " " not in value and not value.startswith("http"))


def _check_no_secrets(data: Any, path: str = "") -> None:
    """Refuse a settings file that seems to hold a key or a password instead of the name of a variable."""
    if isinstance(data, dict):
        for key, value in data.items():
            where = f"{path}.{key}" if path else str(key)
            if re.search(r"(password|secret|token|api_key)$", str(key), re.I) and not str(key).endswith("_env"):
                raise SettingsError(f"{where}: put the value in an environment variable and name it with {key}_env")
            _check_no_secrets(value, where)
    elif isinstance(data, list):
        for position, value in enumerate(data):
            _check_no_secrets(value, f"{path}[{position}]")
    elif isinstance(data, str) and _looks_secret(data) and not path.endswith(("_env", "model", "note", "login_steps", "signed_in_check")):
        raise SettingsError(f"{path}: this looks like a key or a password; keep it in an environment variable instead")


def parse(data: dict[str, Any]) -> Settings:
    _check_no_secrets(data)
    version = str(data.get("hercules_version", PINNED_HERCULES))
    if version != PINNED_HERCULES:
        raise SettingsError(f"hercules_version is pinned at {PINNED_HERCULES}; change it only after testing the tester on the new version")
    targets: dict[str, Target] = {}
    for name, raw in (data.get("targets") or {}).items():
        if not _NAME.match(name):
            raise SettingsError(f"target name {name!r}: use lowercase letters, digits, - or _")
        base = str(raw.get("base_url", "")).rstrip("/")
        if base and not base.startswith(("https://", "http://")):
            raise SettingsError(f"targets.{name}.base_url must start with https:// or http://")
        if "@" in base.split("//", 1)[-1].split("/", 1)[0]:
            raise SettingsError(f"targets.{name}.base_url must not hold a login; roles name the login's environment variables")
        targets[name] = Target(
            name=name,
            base_url=base,
            confirmed=bool(raw.get("confirmed", False)),
            login_path=str(raw.get("login_path", "/")),
            login_steps=tuple(str(step) for step in raw.get("login_steps", ())),
            note=str(raw.get("note", "")),
        )
    if not targets:
        raise SettingsError("add at least one target under [targets.NAME]")
    roles: dict[str, Role] = {}
    for name, raw in (data.get("roles") or {}).items():
        if not _NAME.match(name):
            raise SettingsError(f"role name {name!r}: use lowercase letters, digits, - or _")
        target = str(raw.get("target", ""))
        if target not in targets:
            raise SettingsError(f"roles.{name}.target names no target ({target!r})")
        roles[name] = Role(
            name=name,
            target=target,
            username_env=_env_name(raw.get("username_env"), f"roles.{name}.username_env"),
            password_env=_env_name(raw.get("password_env"), f"roles.{name}.password_env"),
            signed_in_check=str(raw.get("signed_in_check", "")),
            confirmed=bool(raw.get("confirmed", False)),
        )
    build = data.get("build_check") or {}
    jev = data.get("jev") or {}
    reader = data.get("reader") or {}
    browser = data.get("browser") or {}
    run = data.get("run") or {}
    parallel = int(run.get("parallel_runs", 1))
    if parallel != 1:
        raise SettingsError("run.parallel_runs must stay 1: the tester runs one item at a time to keep the Mac cool")
    main, backup = str(browser.get("main", "chromium")), str(browser.get("backup", "webkit"))
    for label, value in (("main", main), ("backup", backup)):
        if value not in ("chromium", "chrome", "msedge", "firefox", "webkit"):
            raise SettingsError(f"browser.{label} must be chromium, chrome, msedge, firefox or webkit")
    egress = str(jev.get("egress", "hybrid"))
    if egress not in ("hybrid", "hybrid-text"):
        raise SettingsError("jev.egress must be hybrid or hybrid-text (JEV runs off the Mac)")
    return Settings(
        hercules_version=version,
        targets=targets,
        roles=roles,
        build_check=BuildCheck(url=str(build.get("url", "")), json_key=str(build.get("json_key", "")), header=str(build.get("header", ""))),
        jev_key_env=_env_name(jev.get("api_key_env", "OPENROUTER_API_KEY"), "jev.api_key_env"),
        reader_provider=str(reader.get("provider", "auto")),
        reader_model=str(reader.get("model", "")),
        reader_key_env=_env_name(reader.get("api_key_env", "OPENROUTER_API_KEY"), "reader.api_key_env"),
        egress=egress,
        browser_main=main,
        browser_backup=backup,
        headless=bool(browser.get("headless", True)),
        video=bool(browser.get("video", True)),
        viewport=str(browser.get("viewport", "1280x800")),
        parallel_runs=parallel,
        explore=bool(run.get("explore", False)),
        telemetry=bool(run.get("telemetry", False)),
        item_timeout_s=int(run.get("item_timeout_s", 600)),
        max_fix_rounds=int(run.get("max_fix_rounds", 2)),
        evidence_dir=str(run.get("evidence_dir", ".super-tester/evidence")),
    )


TEMPLATE = Path(__file__).resolve().parent / "templates" / "super-tester.toml"

# Settings the .env file can give (an empty value leaves the settings file's value).
ENV_SETTINGS = {
    "SUPER_TESTER_CLOSER_OS_URL": ("targets", "closer_os", "base_url"),
    "SUPER_TESTER_CRM_URL": ("targets", "crm", "base_url"),
    "SUPER_TESTER_READER_MODEL": ("reader", "model"),
    "SUPER_TESTER_BUILD_URL": ("build_check", "url"),
    "SUPER_TESTER_BUILD_JSON_KEY": ("build_check", "json_key"),
    "SUPER_TESTER_BUILD_HEADER": ("build_check", "header"),
}


def apply_env(data: dict[str, Any], env: Mapping[str, str]) -> dict[str, Any]:
    """The settings with what the environment (and so the .env file) gives laid over them.

    ``SUPER_TESTER_CONFIRMED`` lists the targets and roles that have been checked, comma-separated, for example
    ``closer_os,crm,admin``; anything not listed keeps its own ``confirmed`` value.
    """
    for name, path in ENV_SETTINGS.items():
        value = (env.get(name) or "").strip()
        if not value:
            continue
        node = data
        for part in path[:-1]:
            node = node.setdefault(part, {})
        node[path[-1]] = value
    for name in (part.strip() for part in (env.get("SUPER_TESTER_CONFIRMED") or "").split(",")):
        for section in ("targets", "roles"):
            if name and name in (data.get(section) or {}):
                data[section][name]["confirmed"] = True
    return data


def load(path: Path | None, env: Mapping[str, str] | None = None) -> Settings:
    """The settings file (the bundled template when there is none), with the environment's settings laid over it."""
    source = path if path is not None and path.is_file() else TEMPLATE
    try:
        data = tomllib.loads(source.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"{source}: {exc}") from exc
    return parse(apply_env(data, env or {}))
