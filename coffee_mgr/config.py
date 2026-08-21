"""Single source of truth for environment configuration.

Two settings here are load-bearing and easy to get wrong.

* **`GOOGLE_CLOUD_LOCATION` is `global`.** Vertex serves the flash-lite tier from the
  global endpoint; naming a region gets you `FAILED_PRECONDITION ... is only available
  via global endpoint`.
* **`COFFEE_ALLOW_LOCAL_EXEC` defaults to off.** Without the Cloud Run sandbox binary,
  `execute_sandbox_command` would otherwise run model-generated shell directly on the
  host. The whole point of this lab is that untrusted code runs somewhere safe, so the
  unsafe path has to be asked for by name.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

PACKAGE_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_ROOT.parent
DATA_DIR = PROJECT_ROOT / "data"

load_dotenv(PROJECT_ROOT / ".env")


class ConfigError(RuntimeError):
    """Raised when a setting is missing or wrong, with a hint on how to fix it."""


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    project: str
    location: str
    model: str
    spreadsheet_id: str
    pos_tab: str
    todo_tab: str
    todo_headers: tuple[str, ...]
    sandbox_timeout_seconds: int
    allow_local_exec: bool
    port: int
    pos_csv_path: Path

    def require_project(self) -> str:
        if not self.project:
            raise ConfigError(
                "GOOGLE_CLOUD_PROJECT is not set. Copy .env.example to .env and fill it in."
            )
        return self.project

    def require_spreadsheet_id(self) -> str:
        if not self.spreadsheet_id:
            raise ConfigError(
                "SPREADSHEET_ID is not set. Take it from the sheet's URL — the long id "
                "between /d/ and /edit — and put it in .env."
            )
        return self.spreadsheet_id


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        project=os.getenv("GOOGLE_CLOUD_PROJECT", "").strip(),
        location=os.getenv("GOOGLE_CLOUD_LOCATION", "global").strip(),
        model=os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip(),
        spreadsheet_id=os.getenv("SPREADSHEET_ID", "").strip(),
        pos_tab=os.getenv("COFFEE_POS_TAB", "POS-2025").strip(),
        todo_tab=os.getenv("COFFEE_TODO_TAB", "TODO-2026").strip(),
        todo_headers=("Task", "Category", "Ceremony", "Date_Added"),
        # The codelab uses 10s. A sandbox start plus an interpreter plus one retry does
        # not reliably fit in that, and a timeout reads to the model as a broken tool.
        sandbox_timeout_seconds=int(os.getenv("SANDBOX_TIMEOUT_SECONDS", "60")),
        allow_local_exec=_flag("COFFEE_ALLOW_LOCAL_EXEC"),
        port=int(os.getenv("PORT", "8080")),
        pos_csv_path=DATA_DIR / "pos_2025.csv",
    )
