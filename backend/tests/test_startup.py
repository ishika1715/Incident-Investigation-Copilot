from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app import __version__
from app.main import API_V1_PREFIX, create_app


def test_module_level_app_imports_without_side_effects():
    import app.main

    assert isinstance(app.main.app, FastAPI)


def test_create_app_wires_settings_engine_and_routes(app, settings):
    assert app.state.settings is settings
    assert app.state.engine.url.database == settings.database_url.removeprefix("sqlite:///")
    assert app.version == __version__
    assert f"{API_V1_PREFIX}/health" in app.openapi()["paths"]


def test_database_is_not_created_until_startup(settings):
    db_file = Path(settings.database_url.removeprefix("sqlite:///"))
    app = create_app(settings)
    assert not db_file.exists()
    with TestClient(app):
        assert db_file.exists()
        assert "incidents" in inspect(app.state.engine).get_table_names()


def test_startup_creates_missing_parent_directory(tmp_path, settings):
    nested = tmp_path / "a" / "b" / "app.db"
    app = create_app(settings.model_copy(update={"database_url": f"sqlite:///{nested}"}))
    with TestClient(app) as client:
        assert client.get(f"{API_V1_PREFIX}/health").status_code == 200
    assert nested.exists()


def test_unknown_route_returns_404(client):
    assert client.get("/api/v1/does-not-exist").status_code == 404
