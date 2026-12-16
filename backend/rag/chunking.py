from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from backend.rag.corpus import DocumentSpec


class ChunkingError(ValueError):
    """Raised when chunking inputs or parameters are invalid."""


@dataclass(frozen=True, slots=True)
class Chunk:
    chunk_id: str
    source_id: str
    title: str
    version: str
    chunk_index: int
    text: str
    status: str
    effective_date: str
    effective_to: str | None

    @property
    def is_active(self) -> bool:
        return self.status == "active"


_BOUNDARY_CHARS = frozenset("\n。！？；;.!?，,")


def chunk_text(
    text: str,
    *,
    max_chars: int = 480,
    overlap_chars: int = 60,
) -> list[str]:
    if not isinstance(text, str):
        raise ChunkingError("text must be a string")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    content = normalized.strip()
    if not content:
        raise ChunkingError("text must be non-empty")
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars <= 0:
        raise ChunkingError("max_chars must be a positive integer")
    if (
        isinstance(overlap_chars, bool)
        or not isinstance(overlap_chars, int)
        or overlap_chars < 0
        or overlap_chars >= max_chars
    ):
        raise ChunkingError("overlap_chars must satisfy 0 <= overlap_chars < max_chars")

    chunks: list[str] = []
    length = len(content)
    start = 0
    while start < length:
        hard_end = min(start + max_chars, length)
        end = hard_end
        if hard_end < length:
            min_boundary = max(start + 1, start + max(max_chars // 2, overlap_chars + 1))
            boundary_pos = -1
            for pos in range(hard_end - 1, min_boundary - 1, -1):
                if content[pos] in _BOUNDARY_CHARS:
                    boundary_pos = pos
                    break
            if boundary_pos >= 0:
                end = boundary_pos + 1
        chunks.append(content[start:end])
        if end >= length:
            break
        next_start = end - overlap_chars if overlap_chars > 0 else end
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def chunk_document(
    document: DocumentSpec,
    *,
    max_chars: int = 480,
    overlap_chars: int = 60,
) -> list[Chunk]:
    if not isinstance(document, DocumentSpec):
        raise ChunkingError("document must be a DocumentSpec")
    if not document.source_id.strip():
        raise ChunkingError("document source_id must be non-empty")
    pieces = chunk_text(document.text, max_chars=max_chars, overlap_chars=overlap_chars)
    return [
        Chunk(
            chunk_id=f"{document.source_id}#chunk-{index}",
            source_id=document.source_id,
            title=document.title,
            version=document.version,
            chunk_index=index,
            text=piece,
            status=document.status,
            effective_date=document.effective_date,
            effective_to=document.effective_to,
        )
        for index, piece in enumerate(pieces)
    ]


def chunk_documents(
    documents: Sequence[DocumentSpec],
    *,
    max_chars: int = 480,
    overlap_chars: int = 60,
) -> list[Chunk]:
    if isinstance(documents, (str, bytes)) or not isinstance(documents, Sequence):
        raise ChunkingError("documents must be a sequence of DocumentSpec")
    chunks: list[Chunk] = []
    for document in documents:
        chunks.extend(
            chunk_document(document, max_chars=max_chars, overlap_chars=overlap_chars)
        )
    return chunks
