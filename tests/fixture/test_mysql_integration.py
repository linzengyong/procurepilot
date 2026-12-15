from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from fixture.app import create_app
from fixture.config import Settings
from fixture.db import create_db_engine
from fixture.models import Base, Draft, DraftQuote, Order, UsedToken
from tests.fixture.helpers import (
    create_draft,
    error_type,
    issue_token,
    set_chaos,
    submit_body,
    submit_order,
)

pytestmark = pytest.mark.mysql

MYSQL_TEST_KEY = "test-hmac-key-0002"
MYSQL_TEST_ADMIN = "test-admin-token-0002"


def _mysql_settings() -> Settings:
    database_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if not database_url:
        pytest.skip(
            "TEST_DATABASE_URL is not set; MySQL integration tests require a disposable MySQL 8.4 database"
        )
    return Settings(
        fixture_database_url=database_url,
        fixture_approval_secret=MYSQL_TEST_KEY,
        fixture_dev_mode=True,
        fixture_admin_token=MYSQL_TEST_ADMIN,
    )


@pytest.fixture
def mysql_app() -> Iterator[FastAPI]:
    settings = _mysql_settings()
    engine = create_db_engine(settings.fixture_database_url)
    Base.metadata.drop_all(engine)
    engine.dispose()

    app = create_app(settings)
    yield app

    engine = app.state.engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def mysql_client(mysql_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(mysql_app) as client:
        yield client


def _count_orders(app: FastAPI) -> int:
    with app.state.session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(Order)) or 0)


def _admin_headers() -> dict[str, str]:
    return {"X-Admin-Token": MYSQL_TEST_ADMIN}


def test_mysql_concurrent_same_key_creates_single_order(
    mysql_client: TestClient, mysql_app: FastAPI
) -> None:
    draft = create_draft(mysql_client)
    tokens = [
        issue_token(mysql_client, draft["draft_id"], run_id=f"run-mysql-{index}")[
            "approval_token"
        ]
        for index in range(2)
    ]
    barrier = threading.Barrier(2)

    def _submit(token: str) -> tuple[int, dict[str, Any]]:
        local_client = TestClient(mysql_app)
        barrier.wait(timeout=15)
        response = local_client.post("/api/orders", json=submit_body(draft, token))
        return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(_submit, tokens))

    assert [status for status, _ in results] == [200, 200]
    assert len({body["order_id"] for _, body in results}) == 1
    assert _count_orders(mysql_app) == 1
    assert mysql_client.get("/api/audit/verify").json()["valid"] is True


def test_mysql_concurrent_distinct_orders_keep_audit_chain_valid(
    mysql_client: TestClient, mysql_app: FastAPI
) -> None:
    skus = ["NS-A1", "NS-L5", "SM-L7", "NS-A1"]
    drafts = [
        create_draft(mysql_client, merchant_id="starmall" if sku == "SM-L7" else "northshop", sku=sku)
        for sku in skus
    ]
    tokens = [
        issue_token(mysql_client, draft["draft_id"], run_id=f"run-mysql-{index}")[
            "approval_token"
        ]
        for index, draft in enumerate(drafts)
    ]
    barrier = threading.Barrier(len(drafts))

    def _submit(item: tuple[dict[str, Any], str]) -> int:
        draft, token = item
        local_client = TestClient(mysql_app)
        barrier.wait(timeout=15)
        response = local_client.post("/api/orders", json=submit_body(draft, token))
        return response.status_code

    with ThreadPoolExecutor(max_workers=len(drafts)) as pool:
        statuses = list(pool.map(_submit, zip(drafts, tokens, strict=True)))

    assert statuses == [200, 200, 200, 200]
    assert _count_orders(mysql_app) == 4
    verified = mysql_client.get("/api/audit/verify").json()
    assert verified["valid"] is True
    assert verified["count"] >= 12


def test_mysql_used_token_rejected_across_keys_and_price_change_409(
    mysql_client: TestClient, mysql_app: FastAPI
) -> None:
    draft = create_draft(mysql_client)
    issued = issue_token(mysql_client, draft["draft_id"])
    first = submit_order(mysql_client, draft, issued["approval_token"])
    assert first.status_code == 200

    second_draft = create_draft(mysql_client)
    reused = submit_order(mysql_client, second_draft, issued["approval_token"])
    assert reused.status_code == 409
    assert error_type(reused) == "approval_token_used"
    assert _count_orders(mysql_app) == 1

    set_chaos(mysql_client, ["price_changed_after_approval"], headers=_admin_headers())
    price_draft = create_draft(mysql_client, sku="NS-L5")
    price_token = issue_token(mysql_client, price_draft["draft_id"])
    rejected = submit_order(mysql_client, price_draft, price_token["approval_token"])
    assert rejected.status_code == 409
    assert error_type(rejected) == "price_changed"
    assert _count_orders(mysql_app) == 1

    reset = mysql_client.post("/_admin/reset", headers=_admin_headers())
    assert reset.status_code == 200
    assert _count_orders(mysql_app) == 0
    assert mysql_client.get("/api/audit/verify").json() == {"valid": True, "count": 0}


def test_mysql_quote_version_chaos_once_and_reconfirm_new_draft(
    mysql_client: TestClient, mysql_app: FastAPI
) -> None:
    set_chaos(
        mysql_client, ["quote_version_changed_after_approval"], headers=_admin_headers()
    )
    draft = create_draft(mysql_client, sku="NS-A1", shipping={"recipient": "张三", "phone": "13800001234", "address": "上海市合成路 100 号"}, invoice={"type": "personal", "title": "张三"})
    issued = issue_token(mysql_client, draft["draft_id"])
    rejected = submit_order(mysql_client, draft, issued["approval_token"])
    assert rejected.status_code == 409
    assert error_type(rejected) == "quote_version_mismatch"
    assert rejected.json()["error"]["current_quote_version"] == 2
    assert rejected.json()["error"]["current_expected_total"] == "3299.00"
    assert _count_orders(mysql_app) == 0

    refreshed = mysql_client.get(f"/api/drafts/{draft['draft_id']}").json()
    assert refreshed["quote_version"] == 2
    assert refreshed["expected_total"] == "3299.00"
    assert refreshed["unit_price"] == "3299.00"
    assert refreshed["payload_hash"] != draft["payload_hash"]
    chaos = mysql_client.get("/_chaos", headers=_admin_headers()).json()
    assert chaos["scenarios"] == []

    with mysql_app.state.session_factory() as session:
        quotes = session.scalars(
            select(DraftQuote).where(DraftQuote.draft_id == draft["draft_id"])
        ).all()
        assert [(q.quote_version, q.expected_total_cents) for q in quotes] == [
            (1, 329900)
        ]
        assert session.scalars(select(UsedToken)).all() == []

    reconfirmed = mysql_client.post(f"/api/drafts/{draft['draft_id']}/reconfirm")
    assert reconfirmed.status_code == 200, reconfirmed.text
    new_draft = reconfirmed.json()
    assert new_draft["draft_id"] != draft["draft_id"]
    assert new_draft["idempotency_key"] != draft["idempotency_key"]
    assert new_draft["payload_hash"] != refreshed["payload_hash"]
    assert new_draft["quote_version"] == 1
    assert new_draft["expected_total"] == "3299.00"
    assert "shipping" not in new_draft and "invoice" not in new_draft
    new_token = issue_token(mysql_client, new_draft["draft_id"])
    accepted = submit_order(mysql_client, new_draft, new_token["approval_token"])
    assert accepted.status_code == 200, accepted.text
    assert _count_orders(mysql_app) == 1
    with mysql_app.state.session_factory() as session:
        assert (
            session.scalar(
                select(func.count()).select_from(Draft).where(Draft.draft_id == draft["draft_id"])
            )
            == 1
        )
    mismatches = mysql_client.get(
        "/api/audit", params={"event_type": "quote_version_mismatch"}
    ).json()
    assert mismatches["count"] == 1
    reconfirmed_events = mysql_client.get(
        "/api/audit", params={"event_type": "draft_reconfirmed"}
    ).json()
    assert reconfirmed_events["count"] == 1
    assert "13800001234" not in json.dumps(reconfirmed_events, ensure_ascii=False)
    assert mysql_client.get("/api/audit/verify").json()["valid"] is True
