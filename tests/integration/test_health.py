from pathlib import Path

from fastapi.testclient import TestClient

from datapilot.app import create_app
from datapilot.config import Settings


def test_health_reports_key_presence_without_secret(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test-secret-123456")
    app = create_app(Settings(workspace_root=tmp_path))

    with TestClient(app) as client:
        first = client.get("/healthz")
        second = client.get("/healthz")

    assert first.status_code == 200
    body = first.json()
    assert body["status"] == "ok"
    assert body["workspace_ready"] is True
    assert body["model_key_configured"] is True
    assert "sk-test-secret-123456" not in first.text
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


def test_missing_key_does_not_block_startup(tmp_path: Path) -> None:
    app = create_app(Settings(workspace_root=tmp_path))

    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["model_key_configured"] is False


def test_app_creates_workspace_directories(tmp_path: Path) -> None:
    app = create_app(Settings(workspace_root=tmp_path))

    with TestClient(app) as client:
        client.get("/healthz")

    for name in ("data", "exports", "logs", "backup"):
        assert (tmp_path / name).is_dir()


def test_default_settings_stay_in_project_root(tmp_path: Path, monkeypatch) -> None:
    from datapilot.config import PROJECT_ROOT

    monkeypatch.chdir(tmp_path)
    settings = Settings()

    assert settings.workspace_root == PROJECT_ROOT
