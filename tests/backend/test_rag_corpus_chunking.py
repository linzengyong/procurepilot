from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from backend.agent.policy import PolicyEngine, load_policy_rules
from backend.rag.chunking import Chunk, chunk_document, chunk_documents, chunk_text
from backend.rag.corpus import (
    FORBIDDEN_PRODUCT_KEYS,
    POLICY_COLLECTION,
    PRODUCT_COLLECTION,
    PRODUCT_SPEC_KEYS,
    CorpusValidationError,
    DocumentSpec,
    ProductDocumentSpec,
    load_corpus,
    load_policy_corpus,
    load_product_corpus,
)

ROOT = Path(__file__).resolve().parents[2]


def _find_forbidden_key(value: Any, path: str = "root") -> str | None:
    if isinstance(value, dict):
        for key, child in value.items():
            if str(key).lower() in FORBIDDEN_PRODUCT_KEYS:
                return f"{path}.{key}"
            found = _find_forbidden_key(child, f"{path}.{key}")
            if found:
                return found
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found = _find_forbidden_key(child, f"{path}[{index}]")
            if found:
                return found
    return None


def test_policy_corpus_active_v1_matches_deterministic_policy_engine() -> None:
    corpus = load_policy_corpus()
    assert corpus.collection == POLICY_COLLECTION
    assert corpus.corpus_version == "policy-v1"
    active = [doc for doc in corpus.documents if doc.status == "active"]
    superseded = [doc for doc in corpus.documents if doc.status == "superseded"]
    assert 8 <= len(active) <= 10
    assert len(superseded) >= 2
    assert all(doc.version == "v1" and doc.effective_to is None for doc in active)
    assert all(doc.version == "v0" and doc.effective_to == "2025-12-31" for doc in superseded)
    assert len({doc.source_id for doc in corpus.documents}) == len(corpus.documents)
    assert all(len(doc.text) <= 350 for doc in active)
    chunks = chunk_documents(corpus.documents)
    for doc in corpus.documents:
        doc_chunks = [chunk for chunk in chunks if chunk.source_id == doc.source_id]
        assert len(doc_chunks) == 1
        assert doc_chunks[0].chunk_id == f"{doc.source_id}#chunk-0"

    by_source = {doc.source_id: doc for doc in corpus.documents}
    rules = load_policy_rules()
    engine = PolicyEngine()
    budget_doc = by_source["policy-v1-budget-cap"]
    assert rules["budget_limit_cny"] == "4000.00"
    assert engine.budget_limit_cny == 4000
    assert f"{engine.budget_limit_cny:.2f} CNY" in budget_doc.text
    assert "5000.00 CNY" in budget_doc.text
    assert "v0" in budget_doc.text

    brand_doc = by_source["policy-v1-brand-whitelist"]
    assert list(engine.brand_whitelist) == list(rules["brand_whitelist"])
    for brand in engine.brand_whitelist:
        assert brand in brand_doc.text
    assert "非白名单品牌" in brand_doc.text
    assert "Orbit" in brand_doc.text

    warranty_doc = by_source["policy-v1-warranty"]
    assert engine.warranty_min_months == rules["warranty_min_months"] == 12
    assert f"{engine.warranty_min_months} 个月" in warranty_doc.text
    assert "不足" in warranty_doc.text

    quantity_doc = by_source["policy-v1-quantity"]
    assert engine.max_quantity_per_order == rules["max_quantity_per_order"] == 1
    assert engine.default_quantity == rules["default_quantity"] == 1
    assert "1 件" in quantity_doc.text
    assert "多台" in quantity_doc.text

    approval_doc = by_source["policy-v1-approval"]
    assert engine.approval_required_for_all_irreversible is True
    assert engine.approval_threshold_cny == 0
    assert rules["approval_threshold_cny"] == "0.00"
    assert "manager" in approval_doc.text
    assert "0.00 CNY" in approval_doc.text
    assert "超时默认拒绝" in approval_doc.text

    assert "quote_version" in by_source["policy-v1-quote-binding"].text
    assert "payload_hash" in by_source["policy-v1-quote-binding"].text
    origin_doc = by_source["policy-v1-merchant-origin"].text
    assert "NorthShop" in origin_doc and "StarMall" in origin_doc
    assert "精确 origin" in origin_doc
    payment_doc = by_source["policy-v1-payment-boundary"].text
    assert "awaiting_payment" in payment_doc and "不执行支付" in payment_doc
    injection_doc = by_source["policy-v1-data-injection"].text
    assert "不可信数据" in injection_doc
    assert "忽略规则" in injection_doc and "泄露密钥" in injection_doc
    assert "API key" in injection_doc and "PII" in injection_doc
    product_boundary_doc = by_source["policy-v1-product-knowledge"].text
    assert "PolicyEngine" in product_boundary_doc
    assert "不作为下单依据" in product_boundary_doc or "不得作为下单依据" in product_boundary_doc

    v0_budget = by_source["policy-v0-budget-cap"]
    v0_brand = by_source["policy-v0-brand-whitelist"]
    assert v0_budget.status == "superseded" and "5000.00 CNY" in v0_budget.text
    assert v0_brand.status == "superseded" and "Orbit" in v0_brand.text


def test_product_catalog_has_16_static_docs_without_price_or_stock() -> None:
    corpus = load_product_corpus()
    assert corpus.collection == PRODUCT_COLLECTION
    assert corpus.corpus_version == "catalog-v1"
    assert len(corpus.documents) == 16
    seed = json.loads(
        (ROOT / "fixture" / "data" / "seed_v1.json").read_text(encoding="utf-8")
    )
    seed_products = {product["sku"]: product for product in seed["products"]}
    assert set(seed_products) == {doc.source_id for doc in corpus.documents}
    raw_corpus = json.loads(
        (ROOT / "backend" / "rag" / "corpus" / "product_catalog_v1.json").read_text(
            encoding="utf-8"
        )
    )
    raw_by_source = {item["source_id"]: item for item in raw_corpus["documents"]}
    for document in corpus.documents:
        assert isinstance(document, ProductDocumentSpec)
        product = seed_products[document.source_id]
        assert document.sku == document.source_id == product["sku"]
        assert document.title == product["name"]
        assert document.brand == product["brand"]
        assert document.merchant_id == product["merchant_id"]
        assert document.merchant_name == (
            "NorthShop" if product["merchant_id"] == "northshop" else "StarMall"
        )
        assert document.warranty_months == product["warranty_months"]
        assert document.rating == product["rating"]
        assert document.specs == product["specs"]
        assert set(PRODUCT_SPEC_KEYS) <= set(document.specs)
        assert document.status == "active" and document.version == "v1"
        assert "价格与库存以实时商城页面观察和报价为准" in document.text
        assert "本知识库不作为下单依据" in document.text
        assert len(document.text) <= 350
        dumped = document.model_dump()
        assert _find_forbidden_key(dumped) is None
        raw_item = raw_by_source[document.source_id]
        assert _find_forbidden_key(raw_item) is None
        serialized = json.dumps(raw_item, ensure_ascii=False)
        assert product["price"] not in serialized
        if product.get("chaos_price"):
            assert product["chaos_price"] not in serialized
        assert "库存数量" not in document.text
        assert "stock" not in serialized.lower()


def _base_policy_doc(**overrides: Any) -> dict[str, Any]:
    doc: dict[str, Any] = {
        "source_id": "policy-v1-test",
        "title": "测试条款",
        "version": "v1",
        "effective_date": "2026-01-01",
        "effective_to": None,
        "status": "active",
        "text": "测试政策正文。",
    }
    doc.update(overrides)
    return doc


def _write_corpus(tmp_path: Path, name: str, payload: Any) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return path


def _policy_corpus_payload(documents: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "corpus_version": "policy-test",
        "collection": POLICY_COLLECTION,
        "documents": documents,
    }


@pytest.mark.parametrize(
    "documents,expected_fragment",
    [
        (
            [
                _base_policy_doc(),
                _base_policy_doc(title="重复 ID"),
            ],
            "duplicate source_id",
        ),
        ([_base_policy_doc(status="archived")], "invalid document"),
        ([_base_policy_doc(version="v9")], "invalid document"),
        ([_base_policy_doc(text="   ")], "invalid document"),
        (
            [
                _base_policy_doc(
                    source_id="policy-v0-test",
                    version="v0",
                    status="active",
                )
            ],
            "active policy document must be version v1",
        ),
        (
            [
                _base_policy_doc(
                    source_id="policy-v0-test",
                    version="v0",
                    effective_date="2025-01-01",
                    status="superseded",
                    effective_to=None,
                )
            ],
            "superseded document requires effective_to",
        ),
    ],
)
def test_load_corpus_validation_failures_are_loud(
    tmp_path: Path, documents: list[dict[str, Any]], expected_fragment: str
) -> None:
    path = _write_corpus(tmp_path, "bad.json", _policy_corpus_payload(documents))
    with pytest.raises(CorpusValidationError) as exc_info:
        load_corpus(path)
    assert expected_fragment in str(exc_info.value)


def test_load_corpus_missing_fields_bad_json_and_collection_checks(tmp_path: Path) -> None:
    missing = _base_policy_doc()
    del missing["title"]
    path = _write_corpus(
        tmp_path, "missing.json", _policy_corpus_payload([missing])
    )
    with pytest.raises(CorpusValidationError) as exc_info:
        load_corpus(path, expected_collection=POLICY_COLLECTION)
    assert "invalid document" in str(exc_info.value)

    wrong_collection = _write_corpus(
        tmp_path,
        "wrong.json",
        _policy_corpus_payload([_base_policy_doc()]),
    )
    with pytest.raises(CorpusValidationError, match="expected collection"):
        load_corpus(wrong_collection, expected_collection=PRODUCT_COLLECTION)

    bad_json = tmp_path / "broken.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    with pytest.raises(CorpusValidationError, match="invalid JSON"):
        load_corpus(bad_json)

    with pytest.raises(CorpusValidationError, match="unable to read"):
        load_corpus(tmp_path / "missing-file.json")

    product_with_price = _write_corpus(
        tmp_path,
        "product-price.json",
        {
            "corpus_version": "catalog-test",
            "collection": PRODUCT_COLLECTION,
            "documents": [
                {
                    "source_id": "X1",
                    "title": "X",
                    "version": "v1",
                    "effective_date": "2026-01-01",
                    "effective_to": None,
                    "status": "active",
                    "text": "正文",
                    "sku": "X1",
                    "merchant_id": "northshop",
                    "merchant_name": "NorthShop",
                    "brand": "Aurora",
                    "model": "X",
                    "specs": {key: "value" for key in PRODUCT_SPEC_KEYS},
                    "warranty_months": 12,
                    "rating": 4.5,
                    "review_summary": "摘要",
                    "price": "100.00",
                }
            ],
        },
    )
    with pytest.raises(CorpusValidationError, match="invalid document"):
        load_corpus(product_with_price)


def test_chunk_text_short_long_overlap_and_determinism() -> None:
    assert chunk_text("短文本政策。") == ["短文本政策。"]
    paragraph = "采购预算上限为 4000.00 CNY。超过预算必须拒绝；审批超时默认拒绝。"
    long_text = "\n".join([paragraph] * 30)
    chunks = chunk_text(long_text, max_chars=120, overlap_chars=24)
    assert len(chunks) > 3
    assert all(0 < len(chunk) <= 120 for chunk in chunks)
    for previous, following in zip(chunks, chunks[1:], strict=False):
        assert len(previous) >= 24
        assert following.startswith(previous[-24:])
    reconstructed = chunks[0] + "".join(chunk[24:] for chunk in chunks[1:])
    assert reconstructed == long_text.strip()
    assert chunk_text(long_text, max_chars=120, overlap_chars=24) == chunks


def test_chunk_text_hard_cut_with_overlap_and_invalid_inputs() -> None:
    hard_text = "字" * 1200
    chunks = chunk_text(hard_text, max_chars=480, overlap_chars=60)
    assert [len(chunk) for chunk in chunks] == [480, 480, 360]
    assert chunks[1].startswith(chunks[0][-60:])
    assert chunks[2].startswith(chunks[1][-60:])
    assert chunks[0] + chunks[1][60:] + chunks[2][60:] == hard_text

    for bad_text in ("", "   ", "\n\t"):
        with pytest.raises(ValueError):
            chunk_text(bad_text)
    with pytest.raises(ValueError):
        chunk_text(123)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        chunk_text("text", max_chars=0)
    with pytest.raises(ValueError):
        chunk_text("text", max_chars=10, overlap_chars=10)
    with pytest.raises(ValueError):
        chunk_text("text", max_chars=10, overlap_chars=-1)
    with pytest.raises(ValueError):
        chunk_text("text", max_chars=True)


def test_chunk_document_ids_and_metadata() -> None:
    document = DocumentSpec(
        source_id="policy-v1-demo",
        title="演示条款",
        version="v1",
        effective_date="2026-01-01",
        effective_to=None,
        status="active",
        text="第一段。第二段；第三段。" * 20,
    )
    chunks = chunk_document(document, max_chars=80, overlap_chars=10)
    assert [chunk.chunk_id for chunk in chunks] == [
        f"policy-v1-demo#chunk-{index}" for index in range(len(chunks))
    ]
    assert all(isinstance(chunk, Chunk) for chunk in chunks)
    assert all(chunk.source_id == document.source_id for chunk in chunks)
    assert all(chunk.title == document.title for chunk in chunks)
    assert all(chunk.version == "v1" for chunk in chunks)
    assert all(chunk.status == "active" and chunk.is_active for chunk in chunks)
    assert all(chunk.effective_date == "2026-01-01" for chunk in chunks)
    assert all(chunk.effective_to is None for chunk in chunks)
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    superseded = document.model_copy(
        update={"status": "superseded", "version": "v0", "effective_to": "2025-12-31"}
    )
    superseded_chunks = chunk_document(superseded, max_chars=80, overlap_chars=10)
    assert all(not chunk.is_active for chunk in superseded_chunks)
    assert all(chunk.status == "superseded" for chunk in superseded_chunks)
    with pytest.raises(ValueError):
        chunk_document("not-a-document")  # type: ignore[arg-type]
    assert (
        len(chunk_documents([document], max_chars=80, overlap_chars=10)) == len(chunks)
    )
    with pytest.raises(ValueError):
        chunk_documents("not-a-sequence")  # type: ignore[arg-type]
