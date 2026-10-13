import pytest
from pydantic import ValidationError

from app.config import BACKEND_DIR, Settings


def test_defaults_are_safe_for_local_development():
    settings = Settings(_env_file=None)
    assert settings.environment == "development"
    assert settings.debug is False
    assert settings.host == "127.0.0.1"
    assert settings.database_url == f"sqlite:///{(BACKEND_DIR / 'data' / 'incident_copilot.db').resolve()}"


def test_environment_variables_override_defaults(monkeypatch):
    monkeypatch.setenv("IIC_ENVIRONMENT", "production")
    monkeypatch.setenv("IIC_PORT", "9001")
    monkeypatch.setenv("IIC_DEBUG", "true")
    settings = Settings(_env_file=None)
    assert settings.environment == "production"
    assert settings.port == 9001
    assert settings.debug is True


def test_env_file_is_read(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("IIC_APP_NAME=From Env File\nIIC_LOG_LEVEL=DEBUG\n")
    settings = Settings(_env_file=env_file)
    assert settings.app_name == "From Env File"
    assert settings.log_level == "DEBUG"


def test_relative_sqlite_path_is_anchored_to_backend_dir():
    settings = Settings(_env_file=None, database_url="sqlite:///./custom/x.db")
    assert settings.database_url == f"sqlite:///{(BACKEND_DIR / 'custom' / 'x.db').resolve()}"


def test_in_memory_sqlite_is_left_alone():
    assert Settings(_env_file=None, database_url="sqlite://").database_url == "sqlite://"


@pytest.mark.parametrize(
    "field, value",
    [
        ("database_url", "postgresql://user:pw@localhost/db"),
        ("environment", "staging"),
        ("log_level", "VERBOSE"),
        ("port", 0),
    ],
)
def test_invalid_settings_are_rejected(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})
