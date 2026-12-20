"""Reads your SEC contact details from config.toml (which is kept out of git)."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.toml"

PLACEHOLDER_EMAILS = {"you@example.com", ""}


class ConfigError(Exception):
    """Raised when the SEC contact details are missing or still placeholders."""


def load_user_agent(config_path: Path = CONFIG_PATH, override: tuple[str, str] | None = None) -> str:
    """Return the User-Agent string the SEC requires: "Name email".

    Looks in config.toml first. Environment variables SEC_NAME and SEC_EMAIL
    override it. `override` (name, email), e.g. from Streamlit's hosted
    secrets, takes priority over both.
    """
    name = email = ""
    if config_path.exists():
        with open(config_path, "rb") as f:
            data = tomllib.load(f)
        sec = data.get("sec", {})
        name = str(sec.get("name", "")).strip()
        email = str(sec.get("email", "")).strip()

    name = os.environ.get("SEC_NAME", name).strip()
    email = os.environ.get("SEC_EMAIL", email).strip()
    if override:
        name, email = (x.strip() for x in override)

    if not name or email in PLACEHOLDER_EMAILS or "@" not in email:
        raise ConfigError(
            "SEC contact details are missing. Copy config.example.toml to "
            "config.toml and put in your own name and email address."
        )
    return f"{name} {email}"
