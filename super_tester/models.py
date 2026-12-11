"""Which model the tester uses: whichever key it finds, so it is not tied to one company.

In order, unless ``SUPER_TESTER_PROVIDER`` names one (openrouter, anthropic or openai):
- ``OPENROUTER_API_KEY``: hybrid mode. JEV (only offered through OpenRouter) makes the decisions, and a model on
  OpenRouter reads the steps.
- ``ANTHROPIC_API_KEY``: Claude on Anthropic's API reads the steps and makes the decisions.
- ``OPENAI_API_KEY``: an OpenAI model reads the steps and makes the decisions.

All three run off the Mac. ``SUPER_TESTER_READER_MODEL`` replaces the default model. The defaults were checked on
Dec 11, 2026 against each provider's model list.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

DEFAULT_MODELS = {
    "openrouter": "anthropic/claude-sonnet-5.5",
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-6.2-astra",
}
KEY_NAMES = {"openrouter": "OPENROUTER_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY"}
ORDER = ("openrouter", "anthropic", "openai")


@dataclass(frozen=True)
class ModelChoice:
    provider: str
    model: str
    key_env: str
    mode: str  # "hybrid" (JEV decides) or "pure" (the one model does everything)
    why: str


def choose(env: Mapping[str, str], *, model: str = "", provider: str = "") -> ModelChoice | None:
    """The model to use, or None when no key is found. ``provider`` and ``model`` come from the settings or the env."""
    wanted = (env.get("SUPER_TESTER_PROVIDER") or provider or "").strip().lower()
    if wanted in ("", "auto"):
        found = next((name for name in ORDER if (env.get(KEY_NAMES[name]) or "").strip()), None)
        if found is None:
            return None
        why = f"{KEY_NAMES[found]} was found"
    elif wanted in KEY_NAMES:
        if not (env.get(KEY_NAMES[wanted]) or "").strip():
            return None
        found, why = wanted, f"SUPER_TESTER_PROVIDER is {wanted}"
    else:
        raise ValueError(f"SUPER_TESTER_PROVIDER must be openrouter, anthropic or openai, not {wanted!r}")
    chosen = (env.get("SUPER_TESTER_READER_MODEL") or model or "").strip() or DEFAULT_MODELS[found]
    return ModelChoice(provider=found, model=chosen, key_env=KEY_NAMES[found], mode="hybrid" if found == "openrouter" else "pure", why=why)
