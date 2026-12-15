from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Structured API error shared across backend routes."""

    def __init__(
        self,
        status_code: int,
        error_type: str,
        message: str,
        *,
        retryable: bool = False,
        suggested_fix: str = "",
        extra: dict[str, Any] | None = None,
        body_extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type
        self.message = message
        self.retryable = retryable
        self.suggested_fix = suggested_fix
        self.extra = extra or {}
        self.body_extra = body_extra or {}

    def to_body(self) -> dict[str, Any]:
        error: dict[str, Any] = {
            "error_type": self.error_type,
            "message": self.message,
            "retryable": self.retryable,
            "suggested_fix": self.suggested_fix,
        }
        error.update(self.extra)
        body: dict[str, Any] = {"error": error}
        body.update(self.body_extra)
        return body
