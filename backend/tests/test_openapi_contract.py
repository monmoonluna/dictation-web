"""The contract must describe what the API actually returns.

Before this file, OpenAPI advertised FastAPI's own `HTTPValidationError`
(`detail` as a list) while `error_handlers.py` sent `detail` as an object. E
had to write a three-branch parser in `ApiError.ts` to survive the mismatch.
These tests compare the generated contract against real responses, so the two
cannot drift apart again.
"""

from fastapi.testclient import TestClient

from app.main import create_app

SECURED_PATHS = [
    ("get", "/api/v1/auth/me"),
    ("get", "/api/v1/users/me"),
    ("patch", "/api/v1/users/me"),
    ("post", "/api/v1/users/me/password"),
    ("get", "/api/v1/users/me/settings"),
    ("put", "/api/v1/users/me/settings"),
    ("get", "/api/v1/lessons"),
    ("post", "/api/v1/lessons"),
    ("post", "/api/v1/lessons/upload"),
    ("get", "/api/v1/lessons/public"),
    ("get", "/api/v1/lessons/{lesson_id}"),
    ("patch", "/api/v1/lessons/{lesson_id}"),
    ("put", "/api/v1/lessons/{lesson_id}/visibility"),
    ("delete", "/api/v1/lessons/{lesson_id}"),
    ("post", "/api/v1/lessons/{lesson_id}/attempts"),
    ("get", "/api/v1/lessons/{lesson_id}/attempts"),
    ("get", "/api/v1/practice/strategies"),
    ("post", "/api/v1/practice/sessions"),
    ("post", "/api/v1/practice/sessions/{session_id}/attempts"),
    ("post", "/api/v1/practice/sessions/{session_id}/skip"),
    ("get", "/api/v1/practice/sessions/{session_id}/hint"),
    ("post", "/api/v1/practice/sessions/{session_id}/finish"),
    ("get", "/api/v1/practice/sessions/{session_id}/result"),
    ("get", "/api/v1/stats/me"),
    ("get", "/api/v1/stats/overview"),
    ("get", "/api/v1/stats/history"),
    ("get", "/api/v1/stats/mistakes"),
    ("post", "/api/v1/lessons/{lesson_id}/jobs"),
    ("get", "/api/v1/jobs/{job_id}"),
]

BODY_PATHS = [
    ("post", "/api/v1/auth/register"),
    ("post", "/api/v1/auth/login"),
    ("post", "/api/v1/auth/refresh"),
    ("patch", "/api/v1/users/me"),
    ("post", "/api/v1/users/me/password"),
    ("put", "/api/v1/users/me/settings"),
    ("post", "/api/v1/lessons"),
    ("post", "/api/v1/lessons/upload"),
    ("patch", "/api/v1/lessons/{lesson_id}"),
    ("put", "/api/v1/lessons/{lesson_id}/visibility"),
    ("post", "/api/v1/lessons/{lesson_id}/attempts"),
    ("post", "/api/v1/practice/sessions"),
    ("post", "/api/v1/practice/sessions/{session_id}/attempts"),
    ("post", "/api/v1/practice/sessions/{session_id}/skip"),
    # A path or query parameter can fail validation just like a body.
    ("get", "/api/v1/lessons"),
    ("get", "/api/v1/lessons/{lesson_id}"),
    ("delete", "/api/v1/lessons/{lesson_id}"),
    ("get", "/api/v1/lessons/{lesson_id}/attempts"),
    ("get", "/api/v1/practice/sessions/{session_id}/hint"),
    ("post", "/api/v1/practice/sessions/{session_id}/finish"),
    ("get", "/api/v1/practice/sessions/{session_id}/result"),
    ("get", "/api/v1/stats/history"),
    ("get", "/api/v1/stats/mistakes"),
    ("post", "/api/v1/lessons/{lesson_id}/jobs"),
    ("get", "/api/v1/jobs/{job_id}"),
]

BODYLESS_PATHS = [
    # No body and no parameters at all, so 422 is impossible.
    ("get", "/api/v1/auth/me"),
    ("get", "/api/v1/users/me"),
    ("get", "/api/v1/users/me/settings"),
    ("get", "/api/v1/health"),
    ("get", "/api/v1/health/db"),
    ("get", "/api/v1/practice/strategies"),
    ("get", "/api/v1/stats/me"),
    ("get", "/api/v1/stats/overview"),
]


def schema() -> dict:
    return create_app().openapi()


def ref_of(operation: dict, status: int) -> str:
    content = operation["responses"][str(status)]["content"]
    return content["application/json"]["schema"]["$ref"]


# --- the envelope is described, and described correctly --------------------


def test_the_error_envelope_is_in_the_contract() -> None:
    schemas = schema()["components"]["schemas"]

    assert schemas["ErrorResponse"]["properties"]["detail"]
    assert set(schemas["ErrorBody"]["properties"]) == {"code", "message"}


def test_fastapis_default_validation_schema_is_gone() -> None:
    """`HTTPValidationError` would be a lie: the handler never emits it."""
    schemas = schema()["components"]["schemas"]

    assert "HTTPValidationError" not in schemas
    assert "ValidationError" not in schemas


def test_the_422_schema_has_the_fields_array() -> None:
    schemas = schema()["components"]["schemas"]
    body = schemas["ValidationErrorBody"]["properties"]

    assert set(body) == {"code", "message", "fields"}


# --- every operation documents what it can really return ------------------


def test_secured_operations_document_401_and_403() -> None:
    paths = schema()["paths"]

    for method, path in SECURED_PATHS:
        responses = paths[path][method]["responses"]
        assert "401" in responses, f"{method.upper()} {path} does not document 401"
        assert "403" in responses, f"{method.upper()} {path} does not document 403"


def test_operations_with_a_body_document_422() -> None:
    paths = schema()["paths"]

    for method, path in BODY_PATHS:
        assert "422" in paths[path][method]["responses"], f"{method.upper()} {path}"


def test_operations_without_a_body_do_not_claim_422() -> None:
    """Overstating the contract is the same defect as understating it."""
    paths = schema()["paths"]

    for method, path in BODYLESS_PATHS:
        assert "422" not in paths[path][method]["responses"], f"{method.upper()} {path}"


def test_register_documents_the_email_conflict() -> None:
    assert "409" in schema()["paths"]["/api/v1/auth/register"]["post"]["responses"]


def test_login_documents_bad_credentials() -> None:
    assert "401" in schema()["paths"]["/api/v1/auth/login"]["post"]["responses"]


def test_error_responses_point_at_the_error_schema() -> None:
    paths = schema()["paths"]

    assert ref_of(paths["/api/v1/users/me"]["get"], 401).endswith("/ErrorResponse")
    assert ref_of(paths["/api/v1/auth/login"]["post"], 422).endswith("/ValidationErrorResponse")


def test_create_lesson_documents_validation_and_domain_errors() -> None:
    operation = schema()["paths"]["/api/v1/lessons"]["post"]

    assert ref_of(operation, 400).endswith("/ErrorResponse")
    assert "INVALID_LESSON" in operation["responses"]["400"]["description"]
    assert ref_of(operation, 422).endswith("/ValidationErrorResponse")


# --- and the real responses match the contract ----------------------------


def test_a_real_401_matches_the_documented_shape(client: TestClient) -> None:
    body = client.get("/api/v1/users/me").json()

    assert set(body) == {"detail"}
    assert set(body["detail"]) == {"code", "message"}
    assert body["detail"]["code"] == "INVALID_TOKEN"


def test_a_real_422_matches_the_documented_shape(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "password123", "full_name": "T"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert set(detail) == {"code", "message", "fields"}
    assert detail["code"] == "VALIDATION_ERROR"
    assert set(detail["fields"][0]) == {"field", "message"}


def test_the_security_scheme_is_bearer(client: TestClient) -> None:
    scheme = schema()["components"]["securitySchemes"]["HTTPBearer"]

    assert scheme["type"] == "http"
    assert scheme["scheme"] == "bearer"


def test_every_operation_has_a_summary() -> None:
    """A summary is what the team reads in /docs. An empty one is a smell."""
    for path, operations in schema()["paths"].items():
        for method, operation in operations.items():
            assert operation.get("summary"), f"{method.upper()} {path} has no summary"


def test_lesson_operations_document_404() -> None:
    """A lesson the caller may not see is a 404, so every id route says so."""
    paths = schema()["paths"]

    for method in ("get", "patch", "delete"):
        responses = paths["/api/v1/lessons/{lesson_id}"][method]["responses"]
        assert "404" in responses, f"{method.upper()} /lessons/{{id}} does not document 404"


def test_submitting_a_lesson_documents_202_409_and_503() -> None:
    """A client has to know the three answers that are not 200: accepted,
    already running, and queue down."""
    responses = schema()["paths"]["/api/v1/lessons/{lesson_id}/jobs"]["post"]["responses"]

    for code in ("202", "404", "409", "503"):
        assert code in responses, f"POST /lessons/{{id}}/jobs does not document {code}"


def test_the_job_schema_carries_version() -> None:
    """E orders SSE events by (version, seq), so the baseline must be in the
    response body, not only in the stream."""
    assert "version" in schema()["components"]["schemas"]["JobResponse"]["properties"]


def test_uploading_a_lesson_documents_201_400_413_415_and_422() -> None:
    """Upload returns 201 on success and documents every media/form refusal."""
    responses = schema()["paths"]["/api/v1/lessons/upload"]["post"]["responses"]

    for code in ("201", "400", "413", "415", "422"):
        assert code in responses, f"POST /lessons/upload does not document {code}"
