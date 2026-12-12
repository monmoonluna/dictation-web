"""The error envelope, as a schema, so the contract stops lying.

Every failure from this API has the same shape: `{"detail": {"code", "message"}}`,
produced by `app/api/middleware/error_handlers.py`. FastAPI's own 422 schema
(`HTTPValidationError`, where `detail` is a list) is **not** what the client
receives, because the handler rewrites it. Declaring these models and the
`responses` maps below is what makes the generated OpenAPI match reality.

`code` is the stable field: clients branch on it. `message` is for humans and
may be reworded at any time.
"""

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str = Field(description="Stable machine-readable code. Branch on this.")
    message: str = Field(description="Human-readable text. Do not branch on this.")


class ErrorResponse(BaseModel):
    detail: ErrorBody

    model_config = {
        "json_schema_extra": {
            "example": {"detail": {"code": "INVALID_TOKEN", "message": "Invalid or expired token"}}
        }
    }


class ValidationFieldError(BaseModel):
    field: str = Field(description="Dotted path inside the request body, or 'body'.")
    message: str


class ValidationErrorBody(ErrorBody):
    fields: list[ValidationFieldError]


class ValidationErrorResponse(BaseModel):
    detail: ValidationErrorBody

    model_config = {
        "json_schema_extra": {
            "example": {
                "detail": {
                    "code": "VALIDATION_ERROR",
                    "message": "The request body is not valid",
                    "fields": [
                        {
                            "field": "email",
                            "message": "value is not a valid email address",
                        }
                    ],
                }
            }
        }
    }


def _error(description: str) -> dict[str, object]:
    return {"model": ErrorResponse, "description": description}


# Attach these to a router or a route so the status codes appear in the
# contract. Without them the client only ever sees 200 and 422 documented.
VALIDATION_RESPONSE: dict[int | str, dict[str, object]] = {
    422: {"model": ValidationErrorResponse, "description": "Request body failed validation"},
}

INVALID_LESSON_RESPONSE: dict[int | str, dict[str, object]] = {
    400: _error("Lesson data violates domain rules (code INVALID_LESSON)"),
}

AUTH_RESPONSES: dict[int | str, dict[str, object]] = {
    401: _error("Missing, malformed or expired access token (code INVALID_TOKEN)"),
    403: _error("The account is disabled (code USER_INACTIVE)"),
}

NOT_FOUND_RESPONSE: dict[int | str, dict[str, object]] = {
    404: _error("The resource does not exist, or is not visible to this caller"),
}

CONFLICT_RESPONSE: dict[int | str, dict[str, object]] = {
    409: _error("The request conflicts with current state (code EMAIL_ALREADY_EXISTS)"),
}

# `code` is the field clients branch on, so a 409 whose documented code is not
# the one the API sends is worse than no 409 at all: E would branch on
# EMAIL_ALREADY_EXISTS and never match. A route that raises a different conflict
# therefore declares its own response rather than reusing the generic one above.
JOB_CONFLICT_RESPONSE: dict[int | str, dict[str, object]] = {
    409: _error("The lesson already has a job in progress (code JOB_ALREADY_RUNNING)"),
}

MEDIA_NOT_STORED_RESPONSE: dict[int | str, dict[str, object]] = {
    409: _error(
        "The lesson's media was never stored on this server (code MEDIA_NOT_STORED): "
        "it was processed from a youtube or podcast URL and nothing was kept"
    ),
}

RATE_LIMIT_RESPONSE: dict[int | str, dict[str, object]] = {
    429: {
        "model": ErrorResponse,
        "description": (
            "Too many calls in the current window (code TOO_MANY_REQUESTS). "
            "`Retry-After` gives the seconds until the next one is accepted."
        ),
        "headers": {
            "Retry-After": {
                "description": "Seconds until the window closes",
                "schema": {"type": "integer"},
            }
        },
    },
}

CREDENTIALS_RESPONSE: dict[int | str, dict[str, object]] = {
    401: _error("Wrong email or password (code INVALID_CREDENTIALS)"),
}

REFRESH_RESPONSE: dict[int | str, dict[str, object]] = {
    401: _error(
        "The refresh token is invalid, expired, or is an access token (code INVALID_TOKEN)"
    ),
}

UPLOAD_ERROR_RESPONSES: dict[int | str, dict[str, object]] = {
    400: _error(
        "The uploaded file or lesson metadata is invalid (code INVALID_MEDIA or INVALID_LESSON)"
    ),
    413: _error("The uploaded media exceeds max_upload_size_mb (code MEDIA_TOO_LARGE)"),
    415: _error(
        "The file extension or magic bytes do not match a supported format "
        "(code UNSUPPORTED_MEDIA_FORMAT)"
    ),
}
