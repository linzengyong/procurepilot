from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from backend.app.errors import AppError


@dataclass(frozen=True)
class DemoUser:
    username: str
    role: str


DEMO_USERS: dict[str, DemoUser] = {
    "employee": DemoUser(username="employee", role="employee"),
    "manager": DemoUser(username="manager", role="manager"),
    "finance": DemoUser(username="finance", role="finance"),
}


def resolve_demo_user(x_demo_user: str | None) -> DemoUser:
    if x_demo_user is None or not x_demo_user.strip():
        raise AppError(
            401,
            "demo_user_required",
            "X-Demo-User header is required",
            suggested_fix="send X-Demo-User: employee | manager | finance",
        )
    key = x_demo_user.strip()
    user = DEMO_USERS.get(key)
    if user is None:
        raise AppError(
            401,
            "unknown_demo_user",
            f"unknown demo user: {key}",
            suggested_fix="use one of the fixed demo users: employee | manager | finance",
            extra={"allowed_demo_users": sorted(DEMO_USERS)},
        )
    return user


def get_demo_user(
    x_demo_user: Annotated[str | None, Header(alias="X-Demo-User")] = None,
) -> DemoUser:
    return resolve_demo_user(x_demo_user)


def require_role(role: str) -> Callable[..., DemoUser]:
    def dependency(user: Annotated[DemoUser, Depends(get_demo_user)]) -> DemoUser:
        if user.role != role:
            raise AppError(
                403,
                "role_forbidden",
                f"role {role} is required for this action",
                suggested_fix=f"send X-Demo-User: {role}",
                extra={"required_role": role, "actual_role": user.role},
            )
        return user

    return dependency
