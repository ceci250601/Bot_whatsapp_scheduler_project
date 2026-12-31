from pathlib import Path

from app.config import get_settings
from app.main import warn_insecure_defaults


ROOT = Path(__file__).resolve().parents[2]


def test_backend_dockerfile_runs_a_single_process():
    dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    assert "gunicorn" not in dockerfile
    assert "--workers\", \"1\"" in dockerfile or "--workers 1" in dockerfile
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "UVICORN_WORKERS" not in compose
    assert "POSTGRES_PASSWORD:-scheduler" in compose
    assert "PGPASSWORD:" in compose
    assert "postgres_data:/var/lib/postgresql/data:ro" not in compose


def test_startup_warns_on_development_secrets(monkeypatch, caplog):
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "cambia-questo-pepper-in-produzione")
    monkeypatch.setenv("META_VERIFY_TOKEN", "riflessologia-verify-token")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://scheduler:scheduler@db:5432/scheduler")
    get_settings.cache_clear()
    with caplog.at_level("WARNING"):
        warnings = warn_insecure_defaults()
    assert any("PRIVACY_HASH_PEPPER" in item for item in warnings)
    assert any("META_VERIFY_TOKEN" in item for item in warnings)
    assert any("POSTGRES_PASSWORD" in item for item in warnings)
    assert "Configurazione non sicura" in caplog.text
    get_settings.cache_clear()


def test_settings_expose_insecure_defaults_flag_without_secrets(client, monkeypatch):
    monkeypatch.setenv("PRIVACY_HASH_PEPPER", "cambia-questo-pepper-in-produzione")
    get_settings.cache_clear()
    body = client.get("/api/settings").json()
    assert body["insecure_defaults"] is True
    dumped = str(body).lower()
    assert "cambia-questo" not in dumped
    assert "pepper" not in dumped
    get_settings.cache_clear()
