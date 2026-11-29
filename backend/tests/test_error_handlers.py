"""Every error must come back in the same shape."""

from fastapi.testclient import TestClient

from app.main import create_app


def test_validation_error_uses_the_common_shape() -> None:
    with TestClient(create_app()) as client:
        response = client.post("/api/v1/auth/register", json={"email": "not-an-email"})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    assert isinstance(detail["fields"], list)
    assert {"field", "message"} <= detail["fields"][0].keys()


def test_unknown_route_uses_the_common_shape() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "NOT_FOUND"


def test_missing_token_uses_the_common_shape() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/users/me")

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "INVALID_TOKEN"


def test_request_id_is_echoed_back() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123"})

    assert response.headers["X-Request-ID"] == "abc-123"


def test_request_id_is_generated_when_absent() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")

    assert len(response.headers["X-Request-ID"]) == 36
