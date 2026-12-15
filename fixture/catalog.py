from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from fixture.canonical import (
    canonical_json,
    cents_to_decimal,
    decimal_to_cents,
    normalize_money,
    now_iso,
)
from fixture.db import write_guard
from fixture.models import (
    AuditEvent,
    AuditLock,
    ChaosState,
    Draft,
    DraftQuote,
    Order,
    Product,
    UsedToken,
)

DATA_DIR = Path(__file__).resolve().parent / "data"
SEED_PATH = DATA_DIR / "seed_v1.json"
POLICY_PATH = DATA_DIR / "policy_v1.json"


def _read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def load_seed() -> dict[str, Any]:
    return _read_json(SEED_PATH)


def load_policy() -> dict[str, Any]:
    return _read_json(POLICY_PATH)


def list_merchants() -> list[dict[str, Any]]:
    seed = load_seed()
    merchants: list[dict[str, Any]] = list(seed.get("merchants", []))
    return merchants


def get_merchant(merchant_id: str) -> dict[str, Any] | None:
    for merchant in list_merchants():
        if merchant.get("id") == merchant_id:
            return merchant
    return None


def is_policy_compliant(product: dict[str, Any], policy: dict[str, Any]) -> bool:
    if "price" in product and product["price"] is not None:
        price = normalize_money(product["price"])
    else:
        price = cents_to_decimal(int(product["price_cents"]))
    budget_limit = normalize_money(policy["budget_limit_cny"])
    if price > budget_limit:
        return False
    if str(product["brand"]) not in set(policy["brand_whitelist"]):
        return False
    if int(product["warranty_months"]) < int(policy["warranty_min_months"]):
        return False
    if int(product["stock"]) <= 0:
        return False
    return True


def product_to_dict(product: Product) -> dict[str, Any]:
    try:
        specs = json.loads(product.specs_json)
    except json.JSONDecodeError:
        specs = {}
    try:
        roles = json.loads(product.roles_json)
    except json.JSONDecodeError:
        roles = []
    return {
        "merchant_id": product.merchant_id,
        "sku": product.sku,
        "name": product.name,
        "brand": product.brand,
        "price": f"{cents_to_decimal(product.price_cents):.2f}",
        "price_cents": product.price_cents,
        "chaos_price": (
            f"{cents_to_decimal(product.chaos_price_cents):.2f}"
            if product.chaos_price_cents is not None
            else None
        ),
        "chaos_price_cents": product.chaos_price_cents,
        "stock": product.stock,
        "lead_time_days": product.lead_time_days,
        "warranty_months": product.warranty_months,
        "rating": product.rating,
        "specs": specs,
        "review_summary": product.review_summary,
        "roles": roles,
        "in_stock": product.stock > 0,
    }


def _product_values_from_seed(item: dict[str, Any]) -> dict[str, Any]:
    chaos_price = item.get("chaos_price")
    return {
        "merchant_id": str(item["merchant_id"]),
        "sku": str(item["sku"]),
        "name": str(item["name"]),
        "brand": str(item["brand"]),
        "price_cents": decimal_to_cents(item["price"]),
        "chaos_price_cents": decimal_to_cents(chaos_price) if chaos_price is not None else None,
        "stock": int(item["stock"]),
        "lead_time_days": int(item["lead_time_days"]),
        "warranty_months": int(item["warranty_months"]),
        "rating": float(item.get("rating", 0.0)),
        "specs_json": canonical_json(item.get("specs", {})),
        "review_summary": str(item.get("review_summary", "")),
        "roles_json": canonical_json(item.get("roles", [])),
    }


def seed_catalog(session: Session, *, overwrite: bool = True) -> int:
    seed = load_seed()
    items = list(seed.get("products", []))
    existing_rows = session.scalars(select(Product)).all()
    existing = {(row.merchant_id, row.sku): row for row in existing_rows}
    desired_keys: set[tuple[str, str]] = set()
    for item in items:
        values = _product_values_from_seed(item)
        key = (str(values["merchant_id"]), str(values["sku"]))
        desired_keys.add(key)
        row = existing.get(key)
        if row is None:
            session.add(Product(**values))
        elif overwrite:
            for field, value in values.items():
                setattr(row, field, value)
    if overwrite:
        for key, row in existing.items():
            if key not in desired_keys:
                session.delete(row)
    return len(items)


def seed_products_for_engine(
    engine: Engine, session_factory: sessionmaker[Session], *, overwrite: bool = True
) -> int:
    with write_guard(engine), session_factory() as session:
        count = seed_catalog(session, overwrite=overwrite)
        session.commit()
        return count


def reset_fixture(engine: Engine, session_factory: sessionmaker[Session]) -> dict[str, int]:
    with write_guard(engine), session_factory() as session:
        for model in (
            UsedToken,
            Order,
            DraftQuote,
            Draft,
            AuditEvent,
            ChaosState,
            AuditLock,
            Product,
        ):
            session.execute(delete(model))
        session.add(AuditLock(id=1, updated_at=now_iso()))
        session.add(ChaosState(id=1, scenarios_json=canonical_json([]), updated_at=now_iso()))
        product_count = seed_catalog(session)
        session.commit()
        return {"products": product_count}


def count_products(session: Session) -> int:
    rows = session.scalars(select(Product)).all()
    return len(rows)


def get_product_row(session: Session, merchant_id: str, sku: str) -> Product | None:
    stmt = select(Product).where(Product.merchant_id == merchant_id, Product.sku == sku)
    return session.scalars(stmt).one_or_none()


def get_product_view(merchant_id: str, sku: str, session: Session) -> dict[str, Any] | None:
    row = get_product_row(session, merchant_id, sku)
    return product_to_dict(row) if row is not None else None


def list_product_views(
    session: Session, merchant_id: str, query: str | None = None
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(Product).where(Product.merchant_id == merchant_id).order_by(Product.id.asc())
    ).all()
    views = [product_to_dict(row) for row in rows]
    if query is None or not query.strip():
        return views
    needle = query.strip().lower()
    matched: list[dict[str, Any]] = []
    for view in views:
        specs = view.get("specs", {})
        spec_text = " ".join(str(value) for value in specs.values()) if isinstance(specs, dict) else ""
        haystack = " ".join(
            [
                str(view["name"]),
                str(view["brand"]),
                str(view["sku"]),
                str(view["review_summary"]),
                spec_text,
            ]
        ).lower()
        if needle in haystack:
            matched.append(view)
    return matched
