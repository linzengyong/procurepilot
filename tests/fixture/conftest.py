from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fixture.app import create_app
from fixture.config import Settings

TEST_APPROVAL_KEY = "test-hmac-key-0001"
TEST_ADMIN_TOKEN = "test-admin-token-0001"


def build_settings(tmp_path: Path, **overrides: Any) -> Settings:
    db_path = tmp_path / "fixture-test.db"
    values: dict[str, Any] = {
        "fixture_database_url": f"sqlite:///{db_path.as_posix()}",
        "fixture_approval_secret": TEST_APPROVAL_KEY,
        "fixture_dev_mode": True,
        "fixture_admin_token": TEST_ADMIN_TOKEN,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return build_settings(tmp_path)


@pytest.fixture
def app(settings: Settings) -> FastAPI:
    return create_app(settings)


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
