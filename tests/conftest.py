"""Shared test setup.

The tools read the spreadsheet id from configuration rather than taking it as an
argument, so every test that touches them needs a configured id. Pinning it here also
means a stray value in a developer's `.env` cannot change what the tests assert.
"""

from __future__ import annotations

import pytest

from coffee_mgr.config import get_settings

TEST_SPREADSHEET_ID = "1TestSheetIdAaAaAaAaAaAaAaAaAaAaAaAaAaAa"


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch):
    monkeypatch.setenv("SPREADSHEET_ID", TEST_SPREADSHEET_ID)
    monkeypatch.setenv("COFFEE_POS_TAB", "POS-2025")
    monkeypatch.setenv("COFFEE_TODO_TAB", "TODO-2026")
    monkeypatch.delenv("COFFEE_ALLOW_LOCAL_EXEC", raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
