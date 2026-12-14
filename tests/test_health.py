from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from wallet.db.session import get_session_factory
from wallet.main import app


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_health_db_ok(client):
    assert client.get("/health/db").json() == {"status": "ok", "database": "up"}


def test_health_db_returns_503_when_database_is_down(client):
    dead = create_engine(
        "postgresql+psycopg://x:y@127.0.0.1:1/none", connect_args={"connect_timeout": 1}
    )
    app.dependency_overrides[get_session_factory] = lambda: sessionmaker(dead)
    try:
        response = client.get("/health/db")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "SERVICE_UNAVAILABLE"


def test_errors_use_problem_json_with_request_id(client):
    response = client.get("/nope", headers={"X-Request-ID": "req-1234567890"})
    body = response.json()
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert body["code"] == "NOT_FOUND" and body["status"] == 404
    assert body["request_id"] == "req-1234567890"
    assert response.headers["x-request-id"] == "req-1234567890"
