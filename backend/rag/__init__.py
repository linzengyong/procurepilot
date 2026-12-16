"""M4a policy RAG foundation: corpus, chunking, Chroma storage, ingestion and citations."""

from backend.rag.chunking import Chunk, ChunkingError, chunk_document, chunk_documents, chunk_text
from backend.rag.citations import Citation, RetrievalHit
from backend.rag.corpus import (
    POLICY_COLLECTION,
    PRODUCT_COLLECTION,
    Corpus,
    CorpusValidationError,
    DocumentSpec,
    ProductDocumentSpec,
    load_corpus,
    load_policy_corpus,
    load_product_corpus,
)
from backend.rag.errors import (
    CollectionMetadataError,
    CollectionModelMismatchError,
    CollectionNotFoundError,
    InvalidRetrievalQueryError,
    RagError,
    RagValidationError,
    VectorStoreError,
)
from backend.rag.retrieval import RagRetriever

__all__ = [
    "POLICY_COLLECTION",
    "PRODUCT_COLLECTION",
    "Chunk",
    "ChunkingError",
    "Citation",
    "CollectionMetadataError",
    "CollectionModelMismatchError",
    "CollectionNotFoundError",
    "Corpus",
    "CorpusValidationError",
    "DocumentSpec",
    "InvalidRetrievalQueryError",
    "ProductDocumentSpec",
    "RagError",
    "RagRetriever",
    "RagValidationError",
    "RetrievalHit",
    "VectorStoreError",
    "chunk_document",
    "chunk_documents",
    "chunk_text",
    "load_corpus",
    "load_policy_corpus",
    "load_product_corpus",
]
