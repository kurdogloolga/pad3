"""OpenAPI building blocks shared by the gateway and the services."""

from typing import Any

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    detail: str = Field(description="Human-readable error; internal exception details are not exposed.")


class ValidationIssue(BaseModel):
    loc: list[str | int] = Field(description="Where the invalid value is.", examples=[["body", "title"]])
    msg: str = Field(examples=["Field required"])
    type: str = Field(examples=["missing"])


class ValidationErrorResponse(BaseModel):
    detail: list[ValidationIssue]


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    service: str


class ReadyResponse(BaseModel):
    status: str = Field(examples=["ready"])


_ERRORS: dict[int, tuple[type[BaseModel], str]] = {
    400: (ErrorResponse, "The request does not contain any changes."),
    401: (ErrorResponse, "Bearer token is missing, invalid or expired."),
    403: (ErrorResponse, "The caller does not have permission."),
    404: (ErrorResponse, "The requested resource was not found."),
    409: (ErrorResponse, "The request conflicts with existing data."),
    422: (ValidationErrorResponse, "Request validation failed."),
    429: (ErrorResponse, "Too many requests; see the Retry-After header."),
    502: (ErrorResponse, "A dependent service is unavailable."),
    503: (ErrorResponse, "The service database is temporarily unavailable."),
    504: (ErrorResponse, "A dependent service timed out."),
}


def errors(*codes: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI `responses` for the error codes an endpoint can really return."""
    return {code: {"model": _ERRORS[code][0], "description": _ERRORS[code][1]} for code in codes}
