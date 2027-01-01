from fastapi.testclient import TestClient

from app.main import app


def test_frontend_origin_is_allowed() -> None:
    response = TestClient(app).get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_unknown_origin_is_not_allowed() -> None:
    response = TestClient(app).get("/health", headers={"Origin": "http://unknown.example"})

    assert "access-control-allow-origin" not in response.headers
