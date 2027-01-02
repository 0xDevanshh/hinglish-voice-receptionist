from fastapi.testclient import TestClient

from app.main import app


def test_frontend_origin_is_allowed() -> None:
    response = TestClient(app).get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_only_the_frontend_may_start_a_call() -> None:
    def preflight(origin: str) -> dict[str, str]:
        return {
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }

    client = TestClient(app)
    allowed = client.options("/voice/calls", headers=preflight("http://localhost:3000"))
    refused = client.options("/voice/calls", headers=preflight("http://unknown.example"))

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in refused.headers


def test_unknown_origin_is_not_allowed() -> None:
    response = TestClient(app).get("/health", headers={"Origin": "http://unknown.example"})

    assert "access-control-allow-origin" not in response.headers
