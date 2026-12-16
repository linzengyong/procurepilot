from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.rag.citations import RetrievalHit
from backend.rag.errors import (
    CollectionAlreadyExistsError,
    CollectionMetadataError,
    CollectionModelMismatchError,
    CollectionNotFoundError,
    RagError,
    VectorStoreError,
)
from backend.rag.vector_store import (
    RAG_SCHEMA_VERSION,
    ChromaVectorStore,
    build_collection_metadata,
)

COLLECTION = "procurement_policy"


def _metadata(name: str = COLLECTION, **overrides: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "schema_version": RAG_SCHEMA_VERSION,
        "embedding_provider": "fake",
        "embedding_model": "hash-test",
        "embedding_dimension": 3,
        "corpus_version": "test-v1",
        "chunk_count": 0,
        "ingested_at": "2026-01-01T00:00:00+00:00",
        "collection": name,
    }
    values.update(overrides)
    return values


def _chunk_metadata(
    chunk_id: str,
    *,
    status: str = "active",
    **overrides: Any,
) -> dict[str, Any]:
    values: dict[str, Any] = {
        "source_id": f"source-{chunk_id}",
        "title": f"title-{chunk_id}",
        "version": "v1" if status == "active" else "v0",
        "chunk_id": chunk_id,
        "chunk_index": 0,
        "status": status,
        "is_active": status == "active",
        "effective_date": "2026-01-01",
        "effective_to": "" if status == "active" else "2025-12-31",
    }
    values.update(overrides)
    return values


def _store(tmp_path: Path) -> ChromaVectorStore:
    return ChromaVectorStore(
        mode="persistent",
        persist_dir=str(tmp_path / "chroma"),
    )


def test_chroma_collection_lifecycle_metadata_and_persistence(tmp_path: Path) -> None:
    store = _store(tmp_path)
    assert store.collection_exists(COLLECTION) is False
    assert store.get_collection_metadata(COLLECTION) is None
    with pytest.raises(CollectionNotFoundError):
        store.count(COLLECTION)
    store.delete_collection(COLLECTION)

    metadata = build_collection_metadata(
        COLLECTION,
        embedding_provider="fake",
        embedding_model="hash-test",
        embedding_dimension=3,
        corpus_version="test-v1",
        chunk_count=0,
        ingested_at="2026-01-01T00:00:00+00:00",
    )
    store.create_collection(COLLECTION, metadata)
    assert store.collection_exists(COLLECTION) is True
    assert store.get_collection_metadata(COLLECTION) == metadata
    with pytest.raises(CollectionAlreadyExistsError):
        store.create_collection(COLLECTION, metadata)
    assert store.count(COLLECTION) == 0

    reopened = _store(tmp_path)
    assert reopened.get_collection_metadata(COLLECTION) == metadata
    reopened.update_collection_metadata(
        COLLECTION, {**metadata, "chunk_count": 7}
    )
    updated_metadata = reopened.get_collection_metadata(COLLECTION)
    assert updated_metadata is not None
    assert updated_metadata["chunk_count"] == 7

    reopened.delete_collection(COLLECTION)
    assert reopened.collection_exists(COLLECTION) is False
    assert reopened.get_collection_metadata(COLLECTION) is None
    reopened.delete_collection(COLLECTION)

    with pytest.raises(RagError) as exc_info:
        ChromaVectorStore(mode="bogus")
    assert exc_info.value.error_type == "chroma_configuration_error"


def test_chroma_metadata_validation_fails_loud(tmp_path: Path) -> None:
    store = _store(tmp_path)
    for bad_metadata, fragment in (
        ({"collection": COLLECTION}, "missing required fields"),
        (_metadata(collection="other_collection"), "does not match"),
        (_metadata(embedding_dimension=0), "embedding_dimension"),
        (_metadata(chunk_count=-1), "chunk_count"),
        (_metadata(ingested_at="not-a-timestamp"), "ingested_at"),
        (_metadata(schema_version=""), "schema_version"),
    ):
        with pytest.raises(CollectionMetadataError) as exc_info:
            store.create_collection(COLLECTION, bad_metadata)
        assert fragment in str(exc_info.value)
    with pytest.raises(RagError):
        store.create_collection(COLLECTION, _metadata(extra=["not-scalar"]))
    with pytest.raises(VectorStoreError):
        store.create_collection("ab", _metadata("ab"))
    assert store.collection_exists(COLLECTION) is False


def test_chroma_upsert_query_cosine_scores_sorting_and_where_filter(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create_collection(COLLECTION, _metadata())
    ids = ["procurement_policy#chunk-0", "procurement_policy#chunk-1", "procurement_policy#chunk-2"]
    metadatas = [
        _chunk_metadata(ids[0], source_id="budget", title="预算"),
        _chunk_metadata(ids[1], source_id="brand", title="品牌"),
        _chunk_metadata(ids[2], status="superseded", source_id="old"),
    ]
    store.upsert(
        COLLECTION,
        ids=ids,
        embeddings=[[1.0, 0.0, 0.0], [0.9, 0.1, 0.0], [0.0, 1.0, 0.0]],
        documents=["budget text", "brand text", "old text"],
        metadatas=metadatas,
    )
    assert store.count(COLLECTION) == 3
    assert sorted(store.list_ids(COLLECTION)) == sorted(ids)

    hits = store.query(COLLECTION, [1.0, 0.0, 0.0], top_k=3)
    assert len(hits) == 3
    assert all(isinstance(hit, RetrievalHit) for hit in hits)
    assert [hit.citation.source_id for hit in hits] == ["budget", "brand", "old"]
    assert hits[0].citation.score == pytest.approx(1.0, abs=1e-4)
    assert hits[0].citation.score >= hits[1].citation.score >= hits[2].citation.score
    assert all(-1.0 <= hit.citation.score <= 1.0 for hit in hits)
    assert all(round(hit.citation.score, 6) == hit.citation.score for hit in hits)
    assert hits[0].text == "budget text"
    assert hits[0].citation.chunk_id == ids[0]
    assert hits[0].citation.chunk_index == 0
    assert hits[0].citation.version == "v1"
    assert hits[0].citation.effective_date == "2026-01-01"
    assert hits[0].to_citation() == hits[0].citation
    dumped = hits[0].model_dump()
    assert "text" not in dumped
    assert dumped["citation"]["source_id"] == "budget"

    active_hits = store.query(
        COLLECTION, [1.0, 0.0, 0.0], top_k=3, where={"is_active": True}
    )
    assert {hit.citation.source_id for hit in active_hits} == {"budget", "brand"}
    superseded_hits = store.query(
        COLLECTION, [0.0, 1.0, 0.0], top_k=3, where={"is_active": False}
    )
    assert [hit.citation.source_id for hit in superseded_hits] == ["old"]
    assert superseded_hits[0].citation.status == "superseded"
    assert superseded_hits[0].citation.version == "v0"
    assert superseded_hits[0].citation.effective_to == "2025-12-31"

    top_two = store.query(COLLECTION, [1.0, 0.0, 0.0], top_k=2)
    assert len(top_two) == 2
    assert len(store.query(COLLECTION, [1.0, 0.0, 0.0], top_k=10)) == 3

    store.delete_ids(COLLECTION, [ids[2]])
    assert store.count(COLLECTION) == 2
    store.delete_ids(COLLECTION, [])

    empty_collection = "product_catalog"
    store.create_collection(empty_collection, _metadata(empty_collection))
    assert store.query(empty_collection, [1.0, 0.0, 0.0], top_k=3) == []


def test_chroma_upsert_and_query_validation_errors(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.create_collection(COLLECTION, _metadata())
    with pytest.raises(RagError, match="at least one record"):
        store.upsert(
            COLLECTION,
            ids=[],
            embeddings=[],
            documents=[],
            metadatas=[],
        )
    with pytest.raises(RagError, match="lengths must match"):
        store.upsert(
            COLLECTION,
            ids=["a"],
            embeddings=[[1.0, 0.0, 0.0]],
            documents=["doc"],
            metadatas=[],
        )
    with pytest.raises(RagError, match="dimension"):
        store.upsert(
            COLLECTION,
            ids=["a", "b"],
            embeddings=[[1.0, 0.0, 0.0], [1.0, 0.0]],
            documents=["a", "b"],
            metadatas=[_chunk_metadata("a"), _chunk_metadata("b")],
        )
    with pytest.raises(CollectionModelMismatchError):
        store.upsert(
            COLLECTION,
            ids=["a"],
            embeddings=[[1.0, 0.0, 0.0, 0.0]],
            documents=["a"],
            metadatas=[_chunk_metadata("a")],
        )
    with pytest.raises(RagError):
        store.upsert(
            COLLECTION,
            ids=["a"],
            embeddings=[[1.0, 0.0, 0.0]],
            documents=["a"],
            metadatas=[_chunk_metadata("a", bad=[1, 2])],
        )
    with pytest.raises(CollectionNotFoundError):
        store.upsert(
            "missing_collection",
            ids=["a"],
            embeddings=[[1.0, 0.0, 0.0]],
            documents=["a"],
            metadatas=[_chunk_metadata("a")],
        )

    with pytest.raises(RagError, match="query embedding"):
        store.query(COLLECTION, [])
    with pytest.raises(RagError, match="top_k"):
        store.query(COLLECTION, [1.0, 0.0, 0.0], top_k=0)
    with pytest.raises(RagError, match="where filter"):
        store.query(COLLECTION, [1.0, 0.0, 0.0], where={})
    with pytest.raises(CollectionModelMismatchError):
        store.query(COLLECTION, [1.0, 0.0])
    with pytest.raises(CollectionNotFoundError):
        store.query("missing_collection", [1.0, 0.0, 0.0])


def test_chroma_none_metadata_values_are_dropped_and_malformed_hits_fail_loud(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    store.create_collection(COLLECTION, _metadata())
    store.upsert(
        COLLECTION,
        ids=["ok#chunk-0"],
        embeddings=[[1.0, 0.0, 0.0]],
        documents=["valid document"],
        metadatas=[_chunk_metadata("ok#chunk-0", optional=None)],
    )
    hit = store.query(COLLECTION, [1.0, 0.0, 0.0], top_k=1)[0]
    assert hit.citation.source_id == "source-ok#chunk-0"

    bad_metadata = _chunk_metadata("bad#chunk-0")
    del bad_metadata["title"]
    store.upsert(
        COLLECTION,
        ids=["bad#chunk-0"],
        embeddings=[[0.0, 1.0, 0.0]],
        documents=["malformed metadata document"],
        metadatas=[bad_metadata],
    )
    with pytest.raises(CollectionMetadataError) as exc_info:
        store.query(COLLECTION, [0.0, 1.0, 0.0], top_k=1)
    assert "missing metadata" in str(exc_info.value)

    store.delete_ids(COLLECTION, ["bad#chunk-0"])
    inconsistent = _chunk_metadata("bad2#chunk-0", status="superseded")
    inconsistent["is_active"] = True
    store.upsert(
        COLLECTION,
        ids=["bad2#chunk-0"],
        embeddings=[[0.0, 1.0, 0.0]],
        documents=["inconsistent active document"],
        metadatas=[inconsistent],
    )
    with pytest.raises(CollectionMetadataError, match="active filter"):
        store.query(COLLECTION, [0.0, 1.0, 0.0], top_k=1)

    store.delete_ids(COLLECTION, ["bad2#chunk-0"])
    wrong_id = _chunk_metadata("expected_id#chunk-0")
    wrong_id["chunk_id"] = "other#chunk-0"
    store.upsert(
        COLLECTION,
        ids=["expected_id#chunk-0"],
        embeddings=[[0.0, 0.0, 1.0]],
        documents=["wrong chunk id document"],
        metadatas=[wrong_id],
    )
    with pytest.raises(CollectionMetadataError, match="chunk id mismatch"):
        store.query(COLLECTION, [0.0, 0.0, 1.0], top_k=1)
