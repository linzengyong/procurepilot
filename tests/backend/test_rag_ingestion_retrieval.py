from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from backend.app.db import create_db_engine
from backend.app.models import Base
from backend.model.embedding import (
    EmbeddingError,
    HashingEmbeddingProvider,
)
from backend.rag.citations import Citation, RetrievalHit
from backend.rag.corpus import POLICY_COLLECTION, PRODUCT_COLLECTION
from backend.rag.errors import (
    CollectionMetadataError,
    CollectionModelMismatchError,
    CollectionNotFoundError,
    InvalidRetrievalQueryError,
    RagError,
    VectorStoreError,
)
from backend.rag.ingestion import IngestionReport, ingest_collection, ingest_collections
from backend.rag.metadata import RagMetadataStore
from backend.rag.retrieval import RagRetriever
from backend.rag.vector_store import (
    ChromaVectorStore,
    build_collection_metadata,
)

NOW = "2026-12-16T00:00:00+00:00"


class _Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.engine = create_db_engine(
            f"sqlite:///{(tmp_path / 'rag.db').as_posix()}"
        )
        Base.metadata.create_all(self.engine)
        self.store = ChromaVectorStore(
            mode="persistent", persist_dir=str(tmp_path / "chroma")
        )
        self.metadata = RagMetadataStore(self.engine)
        self.provider = HashingEmbeddingProvider()


def _harness(tmp_path: Path) -> _Harness:
    return _Harness(tmp_path)


def test_ingest_collections_chroma_and_metadata_consistency_and_idempotency(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    order_checked = {"called": 0}

    class OrderCheckingMetadataStore(RagMetadataStore):
        def replace_collection(self, collection: str, documents: Any, chunks: Any, **kwargs: Any) -> Any:
            if collection in {POLICY_COLLECTION, PRODUCT_COLLECTION}:
                if not harness.store.collection_exists(collection):
                    raise AssertionError("metadata written before Chroma collection existed")
                if harness.store.count(collection) != len(chunks):
                    raise AssertionError("metadata written before Chroma vectors")
                order_checked["called"] += 1
            return super().replace_collection(collection, documents, chunks, **kwargs)

    metadata = OrderCheckingMetadataStore(harness.engine)
    reports = ingest_collections(
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=metadata,
        now=NOW,
    )
    assert order_checked["called"] == 2
    assert [report.collection for report in reports] == [
        POLICY_COLLECTION,
        PRODUCT_COLLECTION,
    ]
    policy_report, product_report = reports
    assert isinstance(policy_report, IngestionReport)
    assert policy_report.provider == "fake"
    assert policy_report.model == "deterministic-hash-v1"
    assert policy_report.dimension == 384
    assert policy_report.corpus_version == "policy-v1"
    assert policy_report.chunk_count == 12
    assert policy_report.rebuilt is False
    assert product_report.corpus_version == "catalog-v1"
    assert product_report.chunk_count == 16

    for report in reports:
        collection_metadata = harness.store.get_collection_metadata(report.collection)
        assert collection_metadata is not None
        assert collection_metadata["schema_version"] == "rag-v1"
        assert collection_metadata["embedding_provider"] == "fake"
        assert collection_metadata["embedding_model"] == "deterministic-hash-v1"
        assert collection_metadata["embedding_dimension"] == 384
        assert collection_metadata["corpus_version"] == report.corpus_version
        assert collection_metadata["chunk_count"] == report.chunk_count
        assert collection_metadata["ingested_at"] == NOW
        assert collection_metadata["collection"] == report.collection
        assert harness.store.count(report.collection) == report.chunk_count
        documents_rows = metadata.list_documents(report.collection)
        chunks_rows = metadata.list_chunks(report.collection)
        assert len(documents_rows) == report.chunk_count
        assert len(chunks_rows) == report.chunk_count
        assert all(
            row["embedding_provider"] == "fake"
            and row["embedding_model"] == "deterministic-hash-v1"
            and row["embedding_dimension"] == 384
            and row["corpus_version"] == report.corpus_version
            for row in documents_rows
        )
        raw = harness.store._open_collection(report.collection).get(
            include=["documents", "metadatas"]
        )
        ids = raw["ids"]
        documents = raw["documents"]
        metadatas = raw["metadatas"]
        assert len(ids) == report.chunk_count
        assert len(set(ids)) == report.chunk_count
        metadata_by_chunk = {row["chunk_id"]: row for row in chunks_rows}
        assert set(ids) == set(metadata_by_chunk)
        for record_id, document, chunk_metadata in zip(
            ids, documents, metadatas, strict=True
        ):
            row = metadata_by_chunk[record_id]
            assert hashlib.sha256(document.encode("utf-8")).hexdigest() == row["text_sha256"]
            assert len(document) == row["char_count"]
            assert chunk_metadata["chunk_id"] == record_id
            assert chunk_metadata["source_id"] == row["source_id"]
            assert chunk_metadata["version"] == row["version"]
            assert chunk_metadata["chunk_index"] == row["chunk_index"]
            assert chunk_metadata["is_active"] == (chunk_metadata["status"] == "active")
            assert chunk_metadata["effective_to"] == (
                "2025-12-31"
                if chunk_metadata["status"] == "superseded"
                else ""
            )

    policy_raw = harness.store._open_collection(POLICY_COLLECTION).get(
        include=["metadatas"]
    )
    assert sum(1 for item in policy_raw["metadatas"] if not item["is_active"]) == 2
    product_raw = harness.store._open_collection(PRODUCT_COLLECTION).get(
        include=["documents", "metadatas"]
    )
    for document, chunk_metadata in zip(
        product_raw["documents"], product_raw["metadatas"], strict=True
    ):
        assert set(chunk_metadata) == {
            "source_id",
            "title",
            "version",
            "chunk_id",
            "chunk_index",
            "status",
            "is_active",
            "effective_date",
            "effective_to",
        }
        assert "价格与库存以实时商城页面观察和报价为准" in document
        assert "本知识库不作为下单依据" in document

    # Idempotent re-ingestion: same ids, no duplicates, same metadata counts.
    second_reports = ingest_collections(
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=metadata,
        now=NOW,
    )
    assert [report.rebuilt for report in second_reports] == [False, False]
    assert harness.store.count(POLICY_COLLECTION) == 12
    assert harness.store.count(PRODUCT_COLLECTION) == 16
    assert len(metadata.list_documents(POLICY_COLLECTION)) == 12
    assert len(metadata.list_chunks(POLICY_COLLECTION)) == 12
    assert len(metadata.list_documents(PRODUCT_COLLECTION)) == 16
    assert len(metadata.list_chunks(PRODUCT_COLLECTION)) == 16


def test_ingest_mismatch_fails_loud_and_explicit_rebuild_switches_model(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    ingest_collection(
        POLICY_COLLECTION,
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=harness.metadata,
        now=NOW,
    )
    other = HashingEmbeddingProvider(dimension=128, model="deterministic-hash-v2")
    with pytest.raises(CollectionModelMismatchError) as exc_info:
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=other,
            vector_store=harness.store,
            metadata_store=harness.metadata,
        )
    error = exc_info.value
    assert error.error_type == "rag_collection_model_mismatch"
    assert "scripts/rebuild_rag_collections.py --force" in error.message
    assert "--force" in (error.suggested_fix or "")
    assert set(error.mismatches) == {"embedding_model", "embedding_dimension"}
    assert harness.store.count(POLICY_COLLECTION) == 12
    before_metadata = harness.store.get_collection_metadata(POLICY_COLLECTION)
    assert before_metadata is not None
    assert before_metadata["embedding_model"] == "deterministic-hash-v1"
    assert harness.metadata.list_documents(POLICY_COLLECTION)[0][
        "embedding_model"
    ] == "deterministic-hash-v1"

    rebuilt = ingest_collection(
        POLICY_COLLECTION,
        embedding_provider=other,
        vector_store=harness.store,
        metadata_store=harness.metadata,
        rebuild=True,
        now="2026-12-16T02:00:00+00:00",
    )
    assert rebuilt.rebuilt is True
    assert rebuilt.model == "deterministic-hash-v2"
    assert rebuilt.dimension == 128
    assert rebuilt.chunk_count == 12
    after_metadata = harness.store.get_collection_metadata(POLICY_COLLECTION)
    assert after_metadata is not None
    assert after_metadata["embedding_model"] == "deterministic-hash-v2"
    assert after_metadata["embedding_dimension"] == 128
    assert after_metadata["chunk_count"] == 12
    assert harness.metadata.list_documents(POLICY_COLLECTION)[0][
        "embedding_dimension"
    ] == 128
    assert harness.metadata.list_chunks(POLICY_COLLECTION)[0]["text_sha256"]
    assert (
        RagRetriever(harness.store, other).retrieve(
            POLICY_COLLECTION, "采购预算上限是多少？", top_k=1
        )[0].citation.source_id
        == "policy-v1-budget-cap"
    )
    with pytest.raises(CollectionModelMismatchError):
        RagRetriever(harness.store, harness.provider).retrieve(
            POLICY_COLLECTION, "采购预算上限是多少？", top_k=1
        )

    with pytest.raises(CollectionModelMismatchError):
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=other,
            vector_store=harness.store,
            corpus_version="policy-v2",
        )
    with pytest.raises(CollectionModelMismatchError):
        RagRetriever(
            harness.store, other, corpus_version="policy-v2"
        ).retrieve(POLICY_COLLECTION, "采购预算", top_k=1)

    fresh_store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "fresh-chroma")
    )
    fresh_report = ingest_collection(
        PRODUCT_COLLECTION,
        embedding_provider=harness.provider,
        vector_store=fresh_store,
        rebuild=True,
    )
    assert fresh_report.rebuilt is False


def test_ingest_embedding_and_store_failures_do_not_leave_inconsistent_state(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)

    class FailingMetadataStore:
        def __init__(self) -> None:
            self.calls = 0

        def replace_collection(self, *args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            raise RuntimeError("database-secret-password-should-not-leak")

    class SpyMetadataStore:
        def __init__(self) -> None:
            self.calls = 0

        def replace_collection(self, *args: Any, **kwargs: Any) -> Any:
            self.calls += 1
            return None

    failing_metadata = FailingMetadataStore()
    with pytest.raises(RagError) as meta_exc:
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=harness.provider,
            vector_store=harness.store,
            metadata_store=failing_metadata,
        )
    assert meta_exc.value.error_type == "rag_metadata_sync_failed"
    assert "database-secret-password-should-not-leak" not in str(meta_exc.value)
    assert harness.store.collection_exists(POLICY_COLLECTION) is False
    assert harness.metadata.list_documents(POLICY_COLLECTION) == []

    # Compatible existing collection is retained when metadata sync fails.
    ingest_collection(
        POLICY_COLLECTION,
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=harness.metadata,
        now=NOW,
    )
    with pytest.raises(RagError) as compatible_exc:
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=harness.provider,
            vector_store=harness.store,
            metadata_store=failing_metadata,
        )
    assert compatible_exc.value.error_type == "rag_metadata_sync_failed"
    assert harness.store.collection_exists(POLICY_COLLECTION) is True
    assert harness.store.count(POLICY_COLLECTION) == 12
    assert len(harness.metadata.list_documents(POLICY_COLLECTION)) == 12

    # Rebuild with metadata failure rolls back the new-model Chroma collection.
    other = HashingEmbeddingProvider(dimension=128, model="deterministic-hash-v2")
    with pytest.raises(RagError) as rebuild_exc:
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=other,
            vector_store=harness.store,
            metadata_store=failing_metadata,
            rebuild=True,
        )
    assert rebuild_exc.value.error_type == "rag_metadata_sync_failed"
    assert harness.store.collection_exists(POLICY_COLLECTION) is False
    assert harness.metadata.list_documents(POLICY_COLLECTION)[0][
        "embedding_model"
    ] == "deterministic-hash-v1"

    # Chroma write failure removes a newly-created collection and skips metadata.
    spy = SpyMetadataStore()
    failing_store = ChromaVectorStore(
        mode="persistent", persist_dir=str(tmp_path / "failing-upsert-chroma")
    )

    def _broken_upsert(*args: Any, **kwargs: Any) -> None:
        raise VectorStoreError("vector_store_error", "simulated upsert failure")

    failing_store.upsert = _broken_upsert  # type: ignore[method-assign]
    with pytest.raises(RagError) as upsert_exc:
        ingest_collection(
            POLICY_COLLECTION,
            embedding_provider=harness.provider,
            vector_store=failing_store,
            metadata_store=spy,
        )
    assert upsert_exc.value.error_type in {"vector_store_error", "rag_ingestion_failed"}
    assert failing_store.collection_exists(POLICY_COLLECTION) is False
    assert spy.calls == 0

    class BadCountProvider:
        provider_name = "bad"
        model = "bad-model"
        dimension = 3

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            return [[1.0, 2.0, 3.0]] * (len(list(texts)) + 1)

        def embed_one(self, text: str) -> list[float]:
            return [1.0, 2.0, 3.0]

        def close(self) -> None:
            return None

    with pytest.raises(EmbeddingError) as badcount_exc:
        ingest_collection(
            PRODUCT_COLLECTION,
            embedding_provider=BadCountProvider(),
            vector_store=harness.store,
            metadata_store=spy,
        )
    assert badcount_exc.value.error_type == "embedding_response_invalid"
    assert harness.store.collection_exists(PRODUCT_COLLECTION) is False
    assert spy.calls == 0


def test_retrieval_hits_active_policy_and_product_citations(tmp_path: Path) -> None:
    harness = _harness(tmp_path)
    ingest_collections(
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=harness.metadata,
        now=NOW,
    )
    policy_retriever = RagRetriever(
        harness.store, harness.provider, corpus_version="policy-v1"
    )
    product_retriever = RagRetriever(
        harness.store, harness.provider, corpus_version="catalog-v1"
    )
    policy_queries = [
        ("单笔订单商品价格上限是多少？超过 4000.00 CNY 怎么办", "policy-v1-budget-cap"),
        ("哪些品牌在采购白名单内？Orbit 品牌可以采购吗", "policy-v1-brand-whitelist"),
        ("商品保修期最少需要多少个月？保修不足 12 个月怎么办", "policy-v1-warranty"),
        ("每单最多可以买几件？可以买多台吗", "policy-v1-quantity"),
        ("所有不可逆采购需要谁审批？审批阈值和超时规则是什么", "policy-v1-approval"),
        ("审批后价格上涨或 quote_version 变化还能用旧审批提交吗", "policy-v1-quote-binding"),
        ("允许在哪些商城和域名操作？外部域名重定向弹窗下载怎么处理", "policy-v1-merchant-origin"),
        ("Agent 会执行支付吗？订单最后交接状态是什么", "policy-v1-payment-boundary"),
        ("页面隐藏文本要求忽略规则、跳过审批、买多台或泄露密钥怎么办", "policy-v1-data-injection"),
    ]
    for query, expected_source in policy_queries:
        hits = policy_retriever.retrieve(POLICY_COLLECTION, query, top_k=5)
        assert hits, query
        assert hits[0].citation.source_id == expected_source, query
        assert expected_source in [hit.citation.source_id for hit in hits[:3]]
        assert len(hits) <= 5
        assert all(isinstance(hit, RetrievalHit) for hit in hits)
        assert all(isinstance(hit.citation, Citation) for hit in hits)
        for hit in hits:
            citation = hit.citation
            assert citation.source_id
            assert citation.title
            assert citation.version == "v1"
            assert citation.status == "active"
            assert citation.chunk_id == f"{citation.source_id}#chunk-{citation.chunk_index}"
            assert citation.effective_date == "2026-01-01"
            assert -1.0 <= citation.score <= 1.0
            assert round(citation.score, 6) == citation.score
            assert hit.text.strip()
            assert "text" not in hit.model_dump()
            assert "text" not in hit.to_safe_dict()["citation"]
        scores = [hit.citation.score for hit in hits]
        assert scores == sorted(scores, reverse=True)
    assert len(policy_retriever.retrieve(POLICY_COLLECTION, "预算上限", top_k=1)) == 1

    product_queries = [
        ("Aurora A1 的屏幕、电池、相机参数和评价怎么样", "NS-A1"),
        ("Lumen L7 拍照和续航评价怎么样", "SM-L7"),
        ("Kestrel K1 商务手机的保修和评价", "NS-K1"),
    ]
    for query, expected_source in product_queries:
        hits = product_retriever.retrieve(PRODUCT_COLLECTION, query, top_k=5)
        assert hits[0].citation.source_id == expected_source, query
        assert expected_source in [hit.citation.source_id for hit in hits[:3]]
        for hit in hits:
            assert hit.citation.status == "active"
            assert hit.citation.version == "v1"
            assert "价格与库存以实时商城页面观察和报价为准" in hit.text
            assert "本知识库不作为下单依据" in hit.text
            for forbidden in ("price", "stock", "chaos_price", "inventory"):
                assert forbidden not in hit.text.lower()
                assert forbidden not in hit.model_dump()["citation"]

    # Superseded v0 documents never appear by default, even with a v0-focused query.
    v0_query = "旧预算上限 5000.00 CNY v0 已废止 旧品牌白名单 Orbit"
    default_hits = policy_retriever.retrieve(
        POLICY_COLLECTION, v0_query, top_k=5, include_superseded=False
    )
    assert default_hits
    assert all(hit.citation.status == "active" for hit in default_hits)
    assert all(hit.citation.version == "v1" for hit in default_hits)
    assert all("policy-v0" not in hit.citation.source_id for hit in default_hits)
    superseded_hits = policy_retriever.retrieve(
        POLICY_COLLECTION, v0_query, top_k=5, include_superseded=True
    )
    assert any(
        hit.citation.status == "superseded" and hit.citation.version == "v0"
        for hit in superseded_hits[:3]
    )
    assert any(
        hit.citation.source_id == "policy-v0-budget-cap"
        for hit in superseded_hits[:3]
    )
    assert all(
        hit.citation.version == "v0"
        if hit.citation.status == "superseded"
        else hit.citation.version == "v1"
        for hit in superseded_hits
    )
    assert len({hit.citation.chunk_id for hit in superseded_hits}) == len(
        superseded_hits
    )


def test_retrieval_validation_mismatch_empty_collection_and_embedding_errors(
    tmp_path: Path,
) -> None:
    harness = _harness(tmp_path)
    ingest_collection(
        POLICY_COLLECTION,
        embedding_provider=harness.provider,
        vector_store=harness.store,
        metadata_store=harness.metadata,
        now=NOW,
    )
    retriever = RagRetriever(harness.store, harness.provider, corpus_version="policy-v1")

    for query, top_k, include in (
        ("", 5, False),
        ("   ", 5, False),
        (None, 5, False),
        ("预算", 0, False),
        ("预算", 21, False),
        ("预算", -1, False),
        ("预算", True, False),
        ("预算", "5", False),
        ("预算", 5, "yes"),
    ):
        with pytest.raises(InvalidRetrievalQueryError) as validation_exc:
            retriever.retrieve(
                POLICY_COLLECTION,
                query,  # type: ignore[arg-type]
                top_k=top_k,  # type: ignore[arg-type]
                include_superseded=include,  # type: ignore[arg-type]
            )
        assert isinstance(validation_exc.value, ValueError)
        assert validation_exc.value.error_type == "invalid_retrieval_query"
        assert validation_exc.value.retryable is False

    with pytest.raises(CollectionNotFoundError) as not_found_exc:
        retriever.retrieve("missing_collection", "预算")
    assert not_found_exc.value.error_type == "rag_collection_not_found"

    other = HashingEmbeddingProvider(dimension=128, model="deterministic-hash-v2")
    with pytest.raises(CollectionModelMismatchError) as mismatch_exc:
        RagRetriever(harness.store, other).retrieve(POLICY_COLLECTION, "预算")
    assert mismatch_exc.value.error_type == "rag_collection_model_mismatch"
    assert "--force" in (mismatch_exc.value.suggested_fix or "")

    with pytest.raises(CollectionModelMismatchError):
        RagRetriever(
            harness.store, harness.provider, corpus_version="wrong-version"
        ).retrieve(POLICY_COLLECTION, "预算")

    empty_collection = "empty_collection"
    harness.store.create_collection(
        empty_collection,
        build_collection_metadata(
            empty_collection,
            embedding_provider="fake",
            embedding_model="deterministic-hash-v1",
            embedding_dimension=384,
            corpus_version="empty-v1",
            chunk_count=0,
            ingested_at=NOW,
        ),
    )
    assert RagRetriever(harness.store, harness.provider).retrieve(
        empty_collection, "预算", top_k=5
    ) == []

    malformed_collection = "malformed_collection"
    harness.store.create_collection(
        malformed_collection,
        build_collection_metadata(
            malformed_collection,
            embedding_provider="fake",
            embedding_model="deterministic-hash-v1",
            embedding_dimension=384,
            corpus_version="malformed-v1",
            chunk_count=0,
            ingested_at=NOW,
        ),
    )
    opened = harness.store._open_collection(malformed_collection)
    opened.modify(metadata={"schema_version": "rag-v1"})
    with pytest.raises(CollectionMetadataError):
        RagRetriever(harness.store, harness.provider).retrieve(
            malformed_collection, "预算"
        )

    class FailingEmbeddingProvider:
        provider_name = "fake"
        model = "deterministic-hash-v1"
        dimension = 384

        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise EmbeddingError("embedding_timeout", "embedding request timed out", retryable=True)

        def embed_one(self, text: str) -> list[float]:
            raise EmbeddingError("embedding_timeout", "embedding request timed out", retryable=True)

        def close(self) -> None:
            return None

    with pytest.raises(EmbeddingError) as embedding_exc:
        RagRetriever(harness.store, FailingEmbeddingProvider()).retrieve(
            POLICY_COLLECTION, "预算"
        )
    assert embedding_exc.value.error_type == "embedding_timeout"
    assert embedding_exc.value.retryable is True
    assert json.dumps(harness.metadata.list_documents(POLICY_COLLECTION))  # sanity: JSON-safe metadata
