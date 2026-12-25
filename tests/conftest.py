from __future__ import annotations

import pytest

from app.config import settings


@pytest.fixture(autouse=True)
def _force_mock_llm_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep tests deterministic & offline even when a local `.env` configures a live LLM."""
    monkeypatch.setattr(settings, "LLM_PROVIDER", "mock")
