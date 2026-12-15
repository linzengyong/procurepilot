from __future__ import annotations

from typing import Any, Protocol

import httpx

_CORE_ERROR_FIELDS = {"error_type", "message", "retryable", "suggested_fix"}


class FixtureErrorResponse(Exception):
    """Structured JSON error returned by the fixture API."""

    def __init__(
        self,
        status_code: int,
        error_type: str,
        message: str,
        *,
        retryable: bool = False,
        suggested_fix: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_type = error_type
        self.message = message
        self.retryable = retryable
        self.suggested_fix = suggested_fix
        self.extra = extra or {}


class FixtureUnavailableError(Exception):
    """Transport failure/timeout while talking to the fixture service."""

    def __init__(self, message: str, *, timeout: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.timeout = timeout


class FixtureGateway(Protocol):
    def healthz(self) -> bool: ...

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def get_draft(self, draft_id: str) -> dict[str, Any]: ...

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]: ...

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]: ...

    def get_order(self, order_id: str) -> dict[str, Any]: ...

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> dict[str, Any]: ...

    def close(self) -> None: ...


class FixtureClient:
    def __init__(
        self,
        base_url: str,
        *,
        admin_token: str = "",
        timeout: float = 5.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.admin_token = admin_token
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        try:
            response = self._client.request(
                method,
                path,
                json=json_body,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise FixtureUnavailableError(
                f"fixture request timed out: {method} {path}", timeout=True
            ) from exc
        except httpx.HTTPError as exc:
            raise FixtureUnavailableError(f"fixture request failed: {method} {path}") from exc
        if response.status_code >= 400:
            error_type = "fixture_error"
            message = response.text[:300] or f"fixture returned HTTP {response.status_code}"
            retryable = False
            suggested_fix = ""
            extra: dict[str, Any] = {}
            try:
                body = response.json()
            except ValueError:
                body = None
            if isinstance(body, dict):
                error_obj = body.get("error")
                if isinstance(error_obj, dict):
                    error_type = str(error_obj.get("error_type") or error_type)
                    message = str(error_obj.get("message") or message)
                    retryable = bool(error_obj.get("retryable", False))
                    suggested_fix = str(error_obj.get("suggested_fix") or "")
                    extra = {
                        str(key): value
                        for key, value in error_obj.items()
                        if key not in _CORE_ERROR_FIELDS
                    }
            if body is None or not isinstance(body, dict) or not isinstance(body.get("error"), dict):
                if response.status_code >= 500:
                    raise FixtureUnavailableError(
                        f"fixture returned HTTP {response.status_code} without structured error"
                    )
            raise FixtureErrorResponse(
                response.status_code,
                error_type,
                message,
                retryable=retryable,
                suggested_fix=suggested_fix,
                extra=extra,
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise FixtureUnavailableError("fixture returned invalid JSON") from exc
        if not isinstance(payload, dict):
            raise FixtureUnavailableError("fixture returned a non-object JSON payload")
        return payload

    def healthz(self, timeout: float = 2.0) -> bool:
        try:
            response = self._client.get("/healthz", timeout=timeout)
            if response.status_code != 200:
                return False
            body = response.json()
        except (httpx.HTTPError, ValueError):
            return False
        return isinstance(body, dict) and body.get("status") == "ok"

    def create_draft(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/drafts", json_body=payload)

    def get_draft(self, draft_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/drafts/{draft_id}")

    def reconfirm_draft(self, draft_id: str) -> dict[str, Any]:
        return self._request("POST", f"/api/drafts/{draft_id}/reconfirm")

    def create_order(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", "/api/orders", json_body=payload)

    def get_order(self, order_id: str) -> dict[str, Any]:
        return self._request("GET", f"/api/orders/{order_id}")

    def get_order_by_idempotency_key(
        self, idempotency_key: str, merchant_id: str | None = None
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"idempotency_key": idempotency_key}
        if merchant_id:
            params["merchant_id"] = merchant_id
        return self._request("GET", "/api/orders", params=params)
