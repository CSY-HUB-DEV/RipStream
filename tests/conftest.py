import pytest

from app import config


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    """Every test gets its own empty download history, so tests never see each other's downloads
    (and never touch your real history.json)."""
    monkeypatch.setattr(config, "HISTORY_FILE", tmp_path / "history.json")