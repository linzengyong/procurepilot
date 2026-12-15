from __future__ import annotations

import pytest

from backend.app.demo_auth import (
    DEMO_USERS,
    DemoUser,
    require_role,
    resolve_demo_user,
)
from backend.app.errors import AppError


def test_demo_auth_known_users_map_to_fixed_roles() -> None:
    assert set(DEMO_USERS) == {"employee", "manager", "finance"}
    assert resolve_demo_user("employee").role == "employee"
    assert resolve_demo_user("manager").role == "manager"
    assert resolve_demo_user("finance").role == "finance"
    assert resolve_demo_user(" employee ").username == "employee"


def test_demo_auth_missing_or_unknown_header_returns_401() -> None:
    for header in (None, "", "   "):
        with pytest.raises(AppError) as exc_info:
            resolve_demo_user(header)
        assert exc_info.value.status_code == 401
        assert exc_info.value.error_type == "demo_user_required"
    with pytest.raises(AppError) as unknown:
        resolve_demo_user("admin")
    assert unknown.value.status_code == 401
    assert unknown.value.error_type == "unknown_demo_user"


def test_demo_auth_role_dependency_forbids_wrong_role_with_403() -> None:
    employee_dep = require_role("employee")
    manager_dep = require_role("manager")
    employee = DemoUser(username="employee", role="employee")
    manager = DemoUser(username="manager", role="manager")
    assert employee_dep(employee) == employee
    assert manager_dep(manager) == manager
    with pytest.raises(AppError) as exc_info:
        employee_dep(manager)
    error = exc_info.value
    assert error.status_code == 403
    assert error.error_type == "role_forbidden"
    body = error.to_body()
    assert body["error"]["error_type"] == "role_forbidden"
    assert body["error"]["required_role"] == "employee"
    assert body["error"]["actual_role"] == "manager"
