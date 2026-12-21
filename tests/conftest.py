import pytest

from app import config


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    """Every test gets its own empty download history, so tests never see each other's downloads
    (and never touch your real history.json)."""
    monkeypatch.setattr(config, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(config, "COOKIES_AUTO_REFRESH", False)    # tests must never open a real browser
    monkeypatch.setattr(config, "DOUYIN_LIVE_LOOKUP", False)