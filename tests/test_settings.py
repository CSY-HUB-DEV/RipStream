import pytest
from fastapi.testclient import TestClient

from app import config, settings
from app.main import app


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "DEFAULT_DOWNLOAD_DIR", tmp_path / "default")
    monkeypatch.delenv("DOWNLOAD_DIR", raising=False)


def test_default_then_saved_then_reset(tmp_path):
    assert settings.get_download_dir() == tmp_path / "default"
    assert settings.download_dir_source() == "default"
    new = tmp_path / "my media"
    settings.set_download_dir(str(new))
    assert new.is_dir()
    assert settings.get_download_dir() == new           # persisted in settings.json
    assert settings.download_dir_source() == "settings.json"
    settings.reset_download_dir()
    assert settings.get_download_dir() == tmp_path / "default"


def test_relative_path_rejected():
    with pytest.raises(ValueError):
        settings.set_download_dir("downloads/here")


def test_env_var_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path / "fromenv"))
    assert settings.get_download_dir() == tmp_path / "fromenv"
    with pytest.raises(PermissionError):
        settings.set_download_dir(str(tmp_path / "x"))


def test_settings_api(tmp_path):
    with TestClient(app) as c:
        assert c.get("/api/settings").json()["source"] == "default"
        r = c.put("/api/settings", json={"download_dir": str(tmp_path / "api dir")})
        assert r.status_code == 200 and r.json()["source"] == "settings.json"
        assert c.get("/api/health").json()["download_dir"].endswith("api dir")
        assert c.put("/api/settings", json={"download_dir": "relative"}).status_code == 400
        assert c.delete("/api/settings/download-dir").json()["source"] == "default"
