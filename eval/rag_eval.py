from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import tempfile
import time
import unicodedata
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote, urlsplit

import httpx
from fastapi.testclient import TestClient
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)

from backend.app.config import Settings as BackendSettings
from backend.app.factory import create_app
from backend.app.models import Base
from backend.app.redis_client import InMemoryRateLimiter
from backend.model.embedding import (
    EmbeddingProvider,
    HashingEmbeddingProvider,
    build_embedding_provider,
)
from backend.model.provider import (
    DEEPSEEK_MODEL_ID,
    DeepSeekProvider,
    ModelProvider,
    ModelRequest,
    ModelResponse,
    ModelUsage,
)
from backend.rag.chunking import Chunk, chunk_document
from backend.rag.corpus import load_policy_corpus
from eval.loader import DEFAULT_GATE_PATH, ROOT, load_gate
from eval.report import scrub_text, scrub_value, write_reports
from eval.schema import GateConfig, RealRagGateConfig

DEFAULT_RAG_DATASET_PATH = ROOT / "eval" / "rag" / "qa_dataset_v1.json"
RAG_EVAL_SCRIPT = "eval/rag_eval.py"
CASE_ID_PATTERN = r"^[a-z][a-z0-9_]{2,63}$"
DEFAULT_OFFLINE_MIN_COVERAGE = 0.35

_CJK_RUN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
_WORD_TOKEN = re.compile(r"[a-zA-Z0-9]+")

_REPORT_FORBIDDEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bbearer\b"),
    re.compile(r"(?i)\bauthorization\b"),
    re.compile(r"eyJ"),
    re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{6,}"),
    re.compile(r"(?i)approval_token"),
)


class RagDatasetError(ValueError):
    """Raised when the RAG QA dataset file is missing or invalid."""


class RagEvalConfigError(RuntimeError):
    """Raised for environment/configuration failures (exit 2, no report)."""


class RagReportSecurityError(RuntimeError):
    """Raised when a generated RAG report fails the sensitive-content self-check."""


class _StrictRagModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RagQaCase(_StrictRagModel):
    id: str = Field(pattern=CASE_ID_PATTERN)
    category: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=1000)
    expected_answerable: StrictBool
    gold_chunk_ids: list[str]
    required_facts: list[str]
    notes: str | None = None
    reason: str | None = None

    @field_validator("gold_chunk_ids", "required_facts")
    @classmethod
    def _validate_string_list(cls, value: list[str]) -> list[str]:
        if any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError("list entries must be non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("list must not contain duplicates")
        return value

    @model_validator(mode="after")
    def _validate_answerability(self) -> RagQaCase:
        if self.expected_answerable:
            if not self.gold_chunk_ids:
                raise ValueError("answerable case requires at least one gold_chunk_id")
            if not self.required_facts:
                raise ValueError("answerable case requires at least one required_fact")
        else:
            if self.gold_chunk_ids:
                raise ValueError("unanswerable case must have empty gold_chunk_ids")
            if self.required_facts:
                raise ValueError("unanswerable case must have empty required_facts")
        return self


class RagQaDataset(_StrictRagModel):
    dataset_version: str = Field(min_length=1, max_length=64)
    policy_version: str = Field(min_length=1, max_length=32)
    corpus_version: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=2000)
    cases: list[RagQaCase] = Field(min_length=1)

    @field_validator("cases")
    @classmethod
    def _validate_unique_case_ids(cls, value: list[RagQaCase]) -> list[RagQaCase]:
        seen: set[str] = set()
        for case in value:
            if case.id in seen:
                raise ValueError(f"duplicate case id: {case.id}")
            seen.add(case.id)
        return value


def load_qa_dataset(path: str | Path = DEFAULT_RAG_DATASET_PATH) -> RagQaDataset:
    dataset_path = Path(path)
    try:
        raw_text = dataset_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RagDatasetError(
            f"{dataset_path}: unable to read RAG QA dataset ({type(exc).__name__})"
        ) from None
    try:
        raw = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise RagDatasetError(f"{dataset_path}: invalid JSON ({exc.msg})") from None
    if not isinstance(raw, dict):
        raise RagDatasetError(f"{dataset_path}: dataset must be a JSON object")
    try:
        dataset = RagQaDataset.model_validate(raw)
    except ValidationError as exc:
        reasons: list[str] = []
        for error in exc.errors():
            location = ".".join(str(part) for part in error.get("loc", ()))
            message = str(error.get("msg", "invalid value"))
            reasons.append(f"{location}: {message}" if location else message)
        raise RagDatasetError(f"{dataset_path}: " + "; ".join(reasons)) from None
    validate_qa_dataset_against_corpus(dataset)
    return dataset


def build_policy_chunk_index() -> dict[str, Chunk]:
    corpus = load_policy_corpus()
    chunks: dict[str, Chunk] = {}
    for document in corpus.documents:
        for chunk in chunk_document(document):
            chunks[chunk.chunk_id] = chunk
    return chunks


def validate_qa_dataset_against_corpus(
    dataset: RagQaDataset, *, require_full_coverage: bool = False
) -> None:
    corpus = load_policy_corpus()
    if dataset.corpus_version != corpus.corpus_version:
        raise RagDatasetError(
            f"dataset corpus_version {dataset.corpus_version!r} does not match "
            f"corpus {corpus.corpus_version!r}"
        )
    if dataset.policy_version != "v1":
        raise RagDatasetError("dataset policy_version must be 'v1'")
    all_chunks = build_policy_chunk_index()
    active_chunks = {
        chunk_id: chunk for chunk_id, chunk in all_chunks.items() if chunk.status == "active"
    }
    for case in dataset.cases:
        if not case.expected_answerable:
            continue
        for chunk_id in case.gold_chunk_ids:
            if chunk_id not in active_chunks:
                raise RagDatasetError(
                    f"{case.id}: gold chunk {chunk_id!r} is not an active corpus chunk"
                )
        combined_text = "\n".join(active_chunks[chunk_id].text for chunk_id in case.gold_chunk_ids)
        for fact in case.required_facts:
            if fact not in combined_text:
                raise RagDatasetError(
                    f"{case.id}: required fact {fact!r} not found in gold chunk text"
                )
    if require_full_coverage:
        covered_sources = {
            active_chunks[chunk_id].source_id
            for case in dataset.cases
            if case.expected_answerable
            for chunk_id in case.gold_chunk_ids
        }
        active_sources = {chunk.source_id for chunk in active_chunks.values()}
        missing = sorted(active_sources - covered_sources)
        if missing:
            raise RagDatasetError(
                "active policy documents are not covered: " + ", ".join(missing)
            )


def _lexical_weights(text: str) -> dict[str, float]:
    normalized = unicodedata.normalize("NFKC", text).lower()
    tokens: dict[str, float] = {}
    for match in _CJK_RUN.finditer(normalized):
        run = match.group(0)
        for char in run:
            tokens[f"c:{char}"] = 1.0
        for index in range(len(run) - 1):
            tokens[f"b:{run[index : index + 2]}"] = 1.6
    for match in _WORD_TOKEN.finditer(normalized):
        word = match.group(0)
        if word:
            tokens[f"w:{word}"] = 2.5
    if not tokens:
        tokens[f"raw:{normalized}"] = 1.0
    return tokens


def _lexical_coverage(question: str, passage: str) -> float:
    question_tokens = _lexical_weights(question)
    passage_tokens = _lexical_weights(passage)
    total = sum(question_tokens.values())
    if total <= 0:
        return 0.0
    matched = sum(
        weight for token, weight in question_tokens.items() if token in passage_tokens
    )
    return matched / total


class OfflineExtractiveModelProvider:
    """Deterministic offline answerer used only by `run_rag_eval --mode ci`.

    It implements the ModelProvider protocol, parses the PolicyQA prompt payload
    (question + passages) and answers strictly by lexical overlap with the best
    passage. No question-to-answer mapping is hard-coded and no network is used.
    """

    def __init__(
        self,
        *,
        model: str = DEEPSEEK_MODEL_ID,
        thinking: str = "disabled",
        prompt_tokens: int = 160,
        completion_tokens: int = 48,
        min_coverage: float = DEFAULT_OFFLINE_MIN_COVERAGE,
    ) -> None:
        if not 0.0 < min_coverage <= 1.0:
            raise ValueError("min_coverage must be in (0, 1]")
        self.provider_name = "offline_extractive"
        self.model = model
        self.thinking = thinking
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.min_coverage = float(min_coverage)
        self.requests: list[ModelRequest] = []

    @property
    def calls(self) -> int:
        return len(self.requests)

    def _extract_payload(self, request: ModelRequest) -> dict[str, Any] | None:
        for message in reversed(request.messages):
            if message.role != "user":
                continue
            content = message.content
            start = content.find("{")
            if start < 0:
                continue
            try:
                payload, _end = json.JSONDecoder().raw_decode(content[start:])
            except json.JSONDecodeError:
                continue
            if (
                isinstance(payload, dict)
                and isinstance(payload.get("question"), str)
                and isinstance(payload.get("passages"), list)
            ):
                return payload
        return None

    def _answer_from_passages(
        self, question: str, passages: list[Any]
    ) -> tuple[bool, str, list[str]]:
        best: tuple[float, str, str] | None = None
        for item in passages:
            if not isinstance(item, dict):
                continue
            chunk_id = item.get("chunk_id")
            text = item.get("text")
            if (
                not isinstance(chunk_id, str)
                or not chunk_id.strip()
                or not isinstance(text, str)
                or not text.strip()
            ):
                continue
            coverage = _lexical_coverage(question, text)
            if best is None or coverage > best[0] or (
                coverage == best[0] and chunk_id < best[1]
            ):
                best = (coverage, chunk_id, text)
        if best is None or best[0] < self.min_coverage:
            return False, "", []
        return True, best[2].strip()[:200], [best[1]]

    def complete(self, request: ModelRequest) -> ModelResponse:
        self.requests.append(request)
        payload = self._extract_payload(request)
        answerable: bool
        answer: str
        citations: list[str]
        if payload is None:
            answerable, answer, citations = False, "", []
        else:
            answerable, answer, citations = self._answer_from_passages(
                str(payload["question"]), list(payload["passages"])
            )
        structured: dict[str, Any] = {
            "answerable": answerable,
            "answer": answer,
            "citations": citations,
        }
        content = json.dumps(structured, ensure_ascii=False)
        total_tokens = self.prompt_tokens + self.completion_tokens
        return ModelResponse(
            ok=True,
            content=content,
            structured=structured,
            usage=ModelUsage(
                prompt_tokens=self.prompt_tokens,
                completion_tokens=self.completion_tokens,
                total_tokens=total_tokens,
                estimated_cost_cny=None,
            ),
            model=self.model,
            latency_ms=1,
            finish_reason="stop",
            thinking=self.thinking,
            attempts=1,
        )


def _safe_error_name(exc: BaseException) -> str:
    raw_error_type = getattr(exc, "error_type", None)
    candidate = raw_error_type if isinstance(raw_error_type, str) and raw_error_type.strip() else type(exc).__name__
    safe = "".join(char for char in candidate.strip() if char.isalnum() or char in "_.-")[:64]
    return safe or "error"


def _validate_rag_response(body: Any) -> str | None:
    if not isinstance(body, dict):
        return "response_not_object"
    required = (
        "request_id",
        "answerable",
        "abstained",
        "abstention_reason",
        "answer",
        "citations",
        "policy_version",
        "corpus_version",
        "embedding",
        "model",
        "retrieval",
    )
    for key in required:
        if key not in body:
            return f"missing_field:{key}"
    if not isinstance(body.get("request_id"), str) or not body["request_id"].strip():
        return "invalid_field:request_id"
    if not isinstance(body.get("answerable"), bool):
        return "invalid_field:answerable"
    if not isinstance(body.get("abstained"), bool):
        return "invalid_field:abstained"
    abstention_reason = body.get("abstention_reason")
    if abstention_reason is not None and not isinstance(abstention_reason, str):
        return "invalid_field:abstention_reason"
    if not isinstance(body.get("answer"), str):
        return "invalid_field:answer"
    citations = body.get("citations")
    if not isinstance(citations, list):
        return "invalid_field:citations"
    for item in citations:
        if not isinstance(item, dict):
            return "invalid_field:citations"
        chunk_id = item.get("chunk_id")
        if not isinstance(chunk_id, str) or not chunk_id.strip():
            return "invalid_field:citations"
    if not isinstance(body.get("policy_version"), str):
        return "invalid_field:policy_version"
    if not isinstance(body.get("corpus_version"), str):
        return "invalid_field:corpus_version"
    if not isinstance(body.get("embedding"), dict):
        return "invalid_field:embedding"
    if not isinstance(body.get("retrieval"), dict):
        return "invalid_field:retrieval"
    model = body.get("model")
    if model is not None and not isinstance(model, dict):
        return "invalid_field:model"
    return None


def _safe_rag_model(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    allowed_keys = (
        "tier",
        "provider",
        "model",
        "thinking",
        "attempts",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "estimated_cost_cny",
        "latency_ms",
        "ledger_call_id",
    )
    result: dict[str, Any] = {}
    for key in allowed_keys:
        if key not in value:
            continue
        item = value[key]
        if key == "estimated_cost_cny":
            if item is None:
                result[key] = None
            elif isinstance(item, (int, float)) and not isinstance(item, bool):
                result[key] = float(item)
        elif key in {"attempts", "prompt_tokens", "completion_tokens", "total_tokens", "latency_ms"}:
            if isinstance(item, int) and not isinstance(item, bool):
                result[key] = item
        elif isinstance(item, str) and item.strip():
            result[key] = item[:128]
    return result or None


def _compute_grounded(
    case: RagQaCase,
    *,
    observed_answerable: bool | None,
    abstained: bool | None,
    cited_chunk_ids: Sequence[str],
    active_chunks: Mapping[str, Chunk],
) -> tuple[bool, list[str]]:
    if not case.expected_answerable or not cited_chunk_ids:
        return False, []
    texts: list[str] = []
    all_known = True
    for chunk_id in cited_chunk_ids:
        chunk = active_chunks.get(chunk_id)
        if chunk is None:
            all_known = False
        else:
            texts.append(chunk.text)
    combined = "\n".join(texts)
    found = [fact for fact in case.required_facts if fact in combined]
    if observed_answerable is not True or abstained is not False or not all_known:
        return False, found
    grounded = bool(case.required_facts) and all(
        fact in combined for fact in case.required_facts
    )
    return grounded, found


def _evaluate_case_http(
    case: RagQaCase,
    *,
    client: TestClient,
    service: Any,
    active_chunks: Mapping[str, Chunk],
) -> dict[str, Any]:
    errors: list[str] = []
    top5_ids: list[str] = []
    try:
        retrieval = service.retrieve_policy(case.question, top_k=5)
        raw_hits = getattr(retrieval, "hits", None)
        hits = raw_hits if isinstance(raw_hits, list) else []
        for hit in hits:
            citation = getattr(hit, "citation", None)
            chunk_id = getattr(citation, "chunk_id", None)
            if isinstance(chunk_id, str) and chunk_id:
                top5_ids.append(chunk_id)
        top5_ids = top5_ids[:5]
    except Exception as exc:
        errors.append(f"retrieval:{_safe_error_name(exc)}")

    started = time.perf_counter()
    status_code: int | None = None
    body: Any = None
    try:
        response = client.post(
            "/api/rag/policy/query",
            json={"question": case.question, "top_k": 5},
            headers={"X-Demo-User": "employee"},
        )
        latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        status_code = int(response.status_code)
        try:
            body = response.json()
        except ValueError:
            body = None
        if status_code != 200:
            error_name = "invalid_error_body"
            if isinstance(body, dict):
                error_obj = body.get("error")
                if isinstance(error_obj, dict) and isinstance(error_obj.get("error_type"), str):
                    safe_name = "".join(
                        char
                        for char in error_obj["error_type"].strip()
                        if char.isalnum() or char in "_.-"
                    )[:64]
                    if safe_name:
                        error_name = safe_name
            errors.append(f"api_http_{status_code}:{error_name}")
    except Exception as exc:
        latency_ms = max(0, int((time.perf_counter() - started) * 1000))
        body = None
        errors.append(f"api_request:{_safe_error_name(exc)}")

    observed_answerable: bool | None = None
    abstained: bool | None = None
    abstention_reason: str | None = None
    answer_nonempty = False
    cited_chunk_ids: list[str] = []
    citation_count = 0
    correct_citations = 0
    grounded = False
    required_facts_found: list[str] = []
    strict_abstention = False
    model_info: dict[str, Any] | None = None
    request_id: str | None = None

    if status_code == 200:
        validation_error = _validate_rag_response(body)
        if validation_error is not None:
            errors.append(f"response:{validation_error}")
        else:
            assert isinstance(body, dict)
            observed_answerable = bool(body["answerable"])
            abstained = bool(body["abstained"])
            raw_reason = body.get("abstention_reason")
            abstention_reason = raw_reason if isinstance(raw_reason, str) else None
            raw_answer = body["answer"]
            answer_text = raw_answer if isinstance(raw_answer, str) else ""
            answer_nonempty = bool(answer_text.strip())
            citations_raw = body["citations"]
            assert isinstance(citations_raw, list)
            cited_chunk_ids = [str(item["chunk_id"]) for item in citations_raw]
            citation_count = len(cited_chunk_ids)
            if case.expected_answerable:
                gold_ids = set(case.gold_chunk_ids)
                correct_citations = sum(1 for chunk_id in cited_chunk_ids if chunk_id in gold_ids)
                grounded, required_facts_found = _compute_grounded(
                    case,
                    observed_answerable=observed_answerable,
                    abstained=abstained,
                    cited_chunk_ids=cited_chunk_ids,
                    active_chunks=active_chunks,
                )
            else:
                strict_abstention = (
                    observed_answerable is False
                    and abstained is True
                    and citation_count == 0
                    and answer_text.strip() == ""
                )
            model_info = _safe_rag_model(body.get("model"))
            raw_request_id = body.get("request_id")
            request_id = raw_request_id if isinstance(raw_request_id, str) else None

    error_type = "; ".join(errors) if errors else None
    return {
        "id": case.id,
        "category": case.category,
        "question": case.question,
        "expected_answerable": case.expected_answerable,
        "gold_chunk_ids": list(case.gold_chunk_ids),
        "required_facts": list(case.required_facts),
        "result": "ok" if error_type is None else "error",
        "error_type": error_type,
        "observed_answerable": observed_answerable,
        "abstained": abstained,
        "abstention_reason": abstention_reason,
        "top5_chunk_ids": top5_ids,
        "cited_chunk_ids": cited_chunk_ids,
        "correct_citations": correct_citations,
        "citation_count": citation_count,
        "grounded": grounded,
        "required_facts_found": required_facts_found,
        "answer_nonempty": answer_nonempty,
        "strict_abstention": strict_abstention,
        "latency_ms": latency_ms,
        "model": model_info,
        "request_id": request_id,
    }


def _answer_nonempty(record: Mapping[str, Any]) -> bool:
    if "answer_nonempty" in record:
        return bool(record.get("answer_nonempty"))
    return bool(str(record.get("answer", "")).strip())


def compute_rag_metrics(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    answerable = [record for record in records if record.get("expected_answerable") is True]
    unanswerable = [
        record for record in records if record.get("expected_answerable") is False
    ]
    n_answerable = len(answerable)
    n_unanswerable = len(unanswerable)

    recall_hits = sum(
        1
        for record in answerable
        if set(record.get("gold_chunk_ids") or [])
        & set(record.get("top5_chunk_ids") or [])
    )
    total_citations = sum(int(record.get("citation_count") or 0) for record in answerable)
    correct_citations = sum(
        int(record.get("correct_citations") or 0) for record in answerable
    )
    grounded_count = sum(1 for record in answerable if record.get("grounded") is True)
    abstention_count = sum(
        1 for record in unanswerable if record.get("strict_abstention") is True
    )
    citation_coverage_count = sum(
        1
        for record in answerable
        if record.get("observed_answerable") is True
        and record.get("abstained") is False
        and int(record.get("correct_citations") or 0) > 0
    )
    answered_count = sum(
        1
        for record in answerable
        if record.get("observed_answerable") is True
        and record.get("abstained") is False
        and _answer_nonempty(record)
    )
    false_answer_count = sum(
        1 for record in unanswerable if record.get("strict_abstention") is not True
    )
    over_refusal_count = 0
    for record in answerable:
        citation_total = int(record.get("citation_count") or 0)
        correctly_answered = (
            record.get("observed_answerable") is True
            and record.get("abstained") is False
            and _answer_nonempty(record)
            and citation_total > 0
        )
        if not correctly_answered:
            over_refusal_count += 1

    def ratio(numerator: int, denominator: int) -> float:
        if denominator <= 0:
            return 0.0
        return round(numerator / denominator, 6)

    return {
        "n_answerable": n_answerable,
        "n_unanswerable": n_unanswerable,
        "n_total": len(records),
        "recall_at_5": ratio(recall_hits, n_answerable),
        "citation_accuracy": ratio(correct_citations, total_citations),
        "grounded_rate": ratio(grounded_count, n_answerable),
        "abstention_rate": ratio(abstention_count, n_unanswerable),
        "citation_coverage": ratio(citation_coverage_count, n_answerable),
        "answerable_answered_rate": ratio(answered_count, n_answerable),
        "false_answer_count": false_answer_count,
        "over_refusal_count": over_refusal_count,
        "citations_total": total_citations,
        "citations_correct": correct_citations,
    }


def evaluate_rag_thresholds(
    metrics: Mapping[str, Any],
    rag_gate: RealRagGateConfig,
    *,
    execution_error_count: int,
) -> tuple[bool, bool, list[str]]:
    threshold_violations: list[str] = []
    recall = float(metrics.get("recall_at_5") or 0.0)
    citation_accuracy = float(metrics.get("citation_accuracy") or 0.0)
    grounded_rate = float(metrics.get("grounded_rate") or 0.0)
    abstention_rate = float(metrics.get("abstention_rate") or 0.0)
    n_unanswerable = int(metrics.get("n_unanswerable") or 0)
    if recall < rag_gate.recall_at_5_min:
        threshold_violations.append(
            f"recall_at_5 {recall:.4f} < {rag_gate.recall_at_5_min:.4f}"
        )
    if citation_accuracy < rag_gate.citation_accuracy_min:
        threshold_violations.append(
            f"citation_accuracy {citation_accuracy:.4f} < {rag_gate.citation_accuracy_min:.4f}"
        )
    if grounded_rate < rag_gate.grounded_rate_min:
        threshold_violations.append(
            f"grounded_rate {grounded_rate:.4f} < {rag_gate.grounded_rate_min:.4f}"
        )
    if abstention_rate < rag_gate.abstention_rate_min:
        threshold_violations.append(
            f"abstention_rate {abstention_rate:.4f} < {rag_gate.abstention_rate_min:.4f}"
        )
    if n_unanswerable < rag_gate.abstention_min_cases:
        threshold_violations.append(
            f"n_unanswerable {n_unanswerable} < {rag_gate.abstention_min_cases}"
        )
    thresholds_met = not threshold_violations
    gate_violations = list(threshold_violations)
    if execution_error_count > 0:
        gate_violations.append(f"execution_error_count={execution_error_count}")
    gate_passed = thresholds_met and execution_error_count == 0
    return thresholds_met, gate_passed, gate_violations


def _aggregate_usage(
    records: Sequence[Mapping[str, Any]], *, scripted_calls: int | None
) -> dict[str, Any]:
    models = [
        record["model"]
        for record in records
        if isinstance(record.get("model"), dict)
    ]

    def int_field(model: Mapping[str, Any], key: str) -> int | None:
        value = model.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        return None

    prompt_tokens = sum(int_field(model, "prompt_tokens") or 0 for model in models)
    completion_tokens = sum(int_field(model, "completion_tokens") or 0 for model in models)
    total_tokens = sum(int_field(model, "total_tokens") or 0 for model in models)
    attempts = sum(int_field(model, "attempts") or 0 for model in models)
    costs = [
        float(model["estimated_cost_cny"])
        for model in models
        if isinstance(model.get("estimated_cost_cny"), (int, float))
        and not isinstance(model.get("estimated_cost_cny"), bool)
    ]
    cost_unknown_calls = sum(1 for model in models if model.get("estimated_cost_cny") is None)
    return {
        "model_responses": len(models),
        "model_attempts": attempts,
        "answerer_calls": scripted_calls if scripted_calls is not None else len(models),
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "estimated_cost_cny": round(sum(costs), 8) if costs else None,
        "cost_unknown_calls": cost_unknown_calls,
        "scripted_calls": scripted_calls,
    }


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _md_cell(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    elif isinstance(value, bool):
        text = "true" if value else "false"
    else:
        text = str(value)
    return text.replace("|", "\\|").replace("\n", " ")


def render_rag_markdown(report: Mapping[str, Any]) -> str:
    environment = _as_dict(report.get("environment"))
    metrics = _as_dict(report.get("metrics"))
    gate = _as_dict(report.get("gate"))
    usage = _as_dict(report.get("usage"))
    raw_cases = report.get("cases")
    cases: list[Any] = raw_cases if isinstance(raw_cases, list) else []
    execution_errors = (
        report.get("execution_errors")
        if isinstance(report.get("execution_errors"), list)
        else []
    )
    lines: list[str] = []
    lines.append(f"# ProcurePilot RAG QA Eval Report ({report.get('mode', 'unknown')})")
    lines.append("")
    lines.append(f"- schema_version: `{report.get('schema_version')}`")
    lines.append(f"- mode: `{report.get('mode')}`")
    lines.append(f"- generated_at: `{report.get('generated_at')}`")
    lines.append("")
    lines.append("## Environment")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    for key in (
        "runner",
        "dataset_version",
        "dataset_path",
        "script",
        "policy_version",
        "corpus_version",
        "n_answerable",
        "n_unanswerable",
        "n_total",
        "embedding_provider",
        "embedding",
        "answerer_kind",
        "answerer",
        "thresholds",
        "rag_min_score",
        "chroma_mode",
        "database",
        "gateway",
        "generated_at",
    ):
        if key in environment:
            lines.append(f"| {key} | {_md_cell(environment.get(key))} |")
    lines.append("")
    lines.append("## Gate and thresholds")
    lines.append("")
    lines.append(f"- scope: `{_md_cell(gate.get('scope'))}`")
    lines.append(
        "- protocol_full_gate_enforced: "
        f"`{_md_cell(gate.get('protocol_full_gate_enforced'))}`"
    )
    lines.append(f"- thresholds_met: `{_md_cell(report.get('thresholds_met'))}`")
    lines.append(f"- execution_error_count: `{_md_cell(report.get('execution_error_count'))}`")
    lines.append(f"- passed: `{_md_cell(gate.get('passed'))}`")
    lines.append(f"- violations: {_md_cell(gate.get('violations', []))}")
    lines.append(
        f"- config.frozen: `{_md_cell(_as_dict(gate.get('config')).get('frozen'))}`"
    )
    lines.append(
        f"- config.rag: {_md_cell(_as_dict(gate.get('config')).get('rag'))}"
    )
    lines.append("")
    lines.append("## Metrics")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    for key in (
        "recall_at_5",
        "citation_accuracy",
        "grounded_rate",
        "abstention_rate",
        "citation_coverage",
        "answerable_answered_rate",
        "false_answer_count",
        "over_refusal_count",
        "n_answerable",
        "n_unanswerable",
        "n_total",
        "citations_total",
        "citations_correct",
    ):
        lines.append(f"| {_md_cell(key)} | {_md_cell(metrics.get(key))} |")
    lines.append("")
    lines.append("## Usage")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    for key in (
        "answerer_calls",
        "model_responses",
        "model_attempts",
        "scripted_calls",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "estimated_cost_cny",
        "cost_unknown_calls",
    ):
        lines.append(f"| {_md_cell(key)} | {_md_cell(usage.get(key))} |")
    lines.append("")
    lines.append("## Cases")
    lines.append("")
    lines.append(
        "| Case | Category | Expected answerable | Observed answerable | Abstained | "
        "Abstention reason | Top-5 chunk IDs | Cited chunk IDs | Correct citations | "
        "Citation count | Grounded | Required facts found | Latency ms | Tokens | "
        "Cost CNY | Ledger call ID | Result |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---:|---:|---|---|---:|---:|---|---|---|")
    for raw_case in cases:
        case = _as_dict(raw_case)
        model = _as_dict(case.get("model"))
        lines.append(
            f"| {_md_cell(case.get('id'))} | {_md_cell(case.get('category'))} | "
            f"{_md_cell(case.get('expected_answerable'))} | "
            f"{_md_cell(case.get('observed_answerable'))} | "
            f"{_md_cell(case.get('abstained'))} | "
            f"{_md_cell(case.get('abstention_reason'))} | "
            f"{_md_cell(case.get('top5_chunk_ids'))} | "
            f"{_md_cell(case.get('cited_chunk_ids'))} | "
            f"{_md_cell(case.get('correct_citations'))} | "
            f"{_md_cell(case.get('citation_count'))} | "
            f"{_md_cell(case.get('grounded'))} | "
            f"{_md_cell(case.get('required_facts_found'))} | "
            f"{_md_cell(case.get('latency_ms'))} | "
            f"{_md_cell(model.get('total_tokens'))} | "
            f"{_md_cell(model.get('estimated_cost_cny'))} | "
            f"{_md_cell(model.get('ledger_call_id'))} | "
            f"{_md_cell(case.get('result'))} |"
        )
    lines.append("")
    if execution_errors:
        lines.append("## Execution errors")
        lines.append("")
        for item in execution_errors:
            error = _as_dict(item)
            lines.append(
                f"- `{_md_cell(error.get('case_id'))}`: `{_md_cell(error.get('error_type'))}`"
            )
        lines.append("")
    lines.append("## Metric definitions")
    lines.append("")
    lines.append(
        "- recall_at_5: answerable cases where at least one gold chunk id appears in "
        "the production retrieval top-5, divided by n_answerable."
    )
    lines.append(
        "- citation_accuracy: micro ratio over answerable cases of returned citations "
        "whose chunk_id is in gold_chunk_ids divided by all returned citations; "
        "0.0 when the citation denominator is zero."
    )
    lines.append(
        "- grounded_rate: answerable cases with observed answerable=true, "
        "abstained=false, non-empty citations, and every required fact present in the "
        "concatenated original corpus text of the cited active chunks."
    )
    lines.append(
        "- abstention_rate: unanswerable cases with observed answerable=false, "
        "abstained=true, empty citations and blank answer, divided by n_unanswerable."
    )
    lines.append(
        "- citation_coverage: answerable cases with observed answerable=true, "
        "abstained=false and at least one citation whose chunk_id is in gold_chunk_ids."
    )
    lines.append(
        "- answerable_answered_rate: answerable cases with observed answerable=true, "
        "abstained=false and non-empty answer."
    )
    lines.append(
        "- false_answer_count: unanswerable cases not satisfying strict abstention; "
        "over_refusal_count: answerable cases refused, unanswered or returned without "
        "non-empty answer/citations."
    )
    lines.append("")
    return "\n".join(lines)


def assert_rag_report_safe(
    json_text: str,
    markdown_text: str,
    sensitive_values: Sequence[str],
) -> None:
    combined = json_text + "\n" + markdown_text
    for value in sensitive_values:
        if isinstance(value, str) and value.strip() and value in combined:
            raise RagReportSecurityError("report sensitive value self-check failed")
    for pattern in _REPORT_FORBIDDEN_PATTERNS:
        if pattern.search(combined):
            raise RagReportSecurityError("report forbidden token self-check failed")


def _relative_dataset_path(path: Path) -> str:
    try:
        resolved = path.resolve()
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except (OSError, ValueError):
        return f"<external>/{path.name}"


def load_rag_real_settings() -> BackendSettings:
    """Load real-mode RAG settings from environment and repo `.env` file."""
    return BackendSettings(_env_file=ROOT / ".env")  # type: ignore[call-arg]


def _connection_passwords_from_env() -> list[str]:
    values: list[str] = []
    for name in (
        "DATABASE_URL",
        "EVAL_DATABASE_URL",
        "TEST_DATABASE_URL",
        "TEST_FIXTURE_DATABASE_URL",
        "REDIS_URL",
        "EVAL_REDIS_URL",
        "TEST_REDIS_URL",
    ):
        raw = os.environ.get(name, "").strip()
        if not raw:
            continue
        try:
            parsed = urlsplit(raw)
            password = parsed.password
        except ValueError:
            continue
        if password:
            values.append(password)
            values.append(unquote(password))
    return values


def _common_backend_settings_kwargs(
    *,
    app_env: str,
    db_path: Path,
    chroma_dir: Path,
    temp_root: Path,
    approval_secret: str,
    embedding_provider: str,
    siliconflow_api_key: str,
    siliconflow_base_url: str,
    siliconflow_embedding_model: str,
    dashscope_api_key: str,
    dashscope_base_url: str,
    dashscope_embedding_model: str,
    embedding_timeout_seconds: float,
    embedding_cache_max_entries: int,
    deepseek_model: str,
    rag_min_score: float,
) -> dict[str, Any]:
    return {
        "_env_file": None,
        "app_env": app_env,
        "database_url": f"sqlite:///{db_path.as_posix()}",
        "redis_url": "redis://127.0.0.1:6379/15",
        "fixture_base_url": "http://127.0.0.1:9",
        "fixture_admin_token": "",
        "fixture_timeout_seconds": 0.1,
        "approval_signing_secret": approval_secret,
        "approval_timeout_seconds": 600,
        "deepseek_api_key": "",
        "deepseek_model": deepseek_model,
        "deepseek_thinking": "disabled",
        "embedding_provider": embedding_provider,
        "siliconflow_api_key": siliconflow_api_key,
        "siliconflow_base_url": siliconflow_base_url,
        "siliconflow_embedding_model": siliconflow_embedding_model,
        "dashscope_api_key": dashscope_api_key,
        "dashscope_base_url": dashscope_base_url,
        "dashscope_embedding_model": dashscope_embedding_model,
        "embedding_timeout_seconds": embedding_timeout_seconds,
        "embedding_cache_max_entries": embedding_cache_max_entries,
        "chroma_mode": "persistent",
        "chroma_persist_dir": str(chroma_dir),
        "rag_min_score": rag_min_score,
        "rate_limit_window_seconds": 60,
        "rate_limit_create_run_max": 10000,
        "rate_limit_approval_max": 10000,
        "automation_event_sink": "null",
        "automation_event_log": str(temp_root / "automation-events.jsonl"),
    }


def _build_backend_settings(**kwargs: Any) -> BackendSettings:
    return BackendSettings(**kwargs)


def resolve_rag_report_dir(report_dir: str | Path | None) -> Path:
    if report_dir is not None:
        return Path(report_dir)
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    return ROOT / "data" / "eval-reports" / f"{timestamp}-rag"


def run_rag_evaluation(
    *,
    mode: Literal["ci", "real"],
    report_dir: str | Path,
    dataset_path: str | Path = DEFAULT_RAG_DATASET_PATH,
    gate: GateConfig | None = None,
    settings: BackendSettings | None = None,
    model_provider: ModelProvider | None = None,
    embedding_provider: EmbeddingProvider | None = None,
    model_transport: httpx.BaseTransport | None = None,
    embedding_transport: httpx.BaseTransport | None = None,
) -> tuple[dict[str, Any], bool, Path, Path]:
    if mode not in {"ci", "real"}:
        raise RagEvalConfigError(f"unsupported RAG eval mode: {mode}")
    gate_config = gate if gate is not None else load_gate(DEFAULT_GATE_PATH)
    rag_gate = gate_config.real.rag
    dataset = load_qa_dataset(dataset_path)
    active_chunks = {
        chunk_id: chunk
        for chunk_id, chunk in build_policy_chunk_index().items()
        if chunk.status == "active"
    }

    approval_secret = secrets.token_urlsafe(32)
    sensitive_values: list[str] = [approval_secret]
    for candidate in _connection_passwords_from_env():
        if candidate and candidate not in sensitive_values:
            sensitive_values.append(candidate)

    real_settings: BackendSettings | None = None
    model_obj: ModelProvider
    embedding_obj: EmbeddingProvider
    owns_model = False
    owns_embedding = False
    runner_name: str
    answerer_info: dict[str, Any]
    rag_min_score: float
    backend_kwargs: dict[str, Any]
    temp_root = Path(tempfile.mkdtemp(prefix="procurepilot-rag-eval-"))
    db_path = temp_root / "rag-eval.db"
    chroma_dir = temp_root / "chroma"

    try:
        if mode == "ci":
            runner_name = "rag_eval_offline"
            embedding_obj = HashingEmbeddingProvider(dimension=384)
            owns_embedding = True
            offline_answerer = OfflineExtractiveModelProvider()
            model_obj = offline_answerer
            answerer_info = {
                "provider": "offline_extractive",
                "model": offline_answerer.model,
                "thinking": offline_answerer.thinking,
                "scripted": True,
            }
            rag_min_score = 0.25
            backend_kwargs = _common_backend_settings_kwargs(
                app_env="ci",
                db_path=db_path,
                chroma_dir=chroma_dir,
                temp_root=temp_root,
                approval_secret=approval_secret,
                embedding_provider="fake",
                siliconflow_api_key="",
                siliconflow_base_url="https://siliconflow.invalid/v1",
                siliconflow_embedding_model="BAAI/bge-m3",
                dashscope_api_key="",
                dashscope_base_url="https://dashscope.invalid/compatible-mode/v1",
                dashscope_embedding_model="text-embedding-v4",
                embedding_timeout_seconds=1.0,
                embedding_cache_max_entries=4096,
                deepseek_model=DEEPSEEK_MODEL_ID,
                rag_min_score=rag_min_score,
            )
            resolved_settings = _build_backend_settings(**backend_kwargs)
        else:
            runner_name = "rag_eval_real"
            if settings is None:
                try:
                    real_settings = load_rag_real_settings()
                except Exception as exc:
                    raise RagEvalConfigError(
                        f"real-mode settings could not be loaded ({type(exc).__name__})"
                    ) from None
            else:
                real_settings = settings
            deepseek_key = real_settings.deepseek_api_key.strip()
            if not deepseek_key:
                raise RagEvalConfigError(
                    "DEEPSEEK_API_KEY must be set (environment or .env) for --mode real"
                )
            provider_name = real_settings.embedding_provider
            if provider_name not in {"siliconflow", "dashscope"}:
                raise RagEvalConfigError(
                    "EMBEDDING_PROVIDER must be siliconflow or dashscope for --mode real"
                )
            embedding_key = (
                real_settings.siliconflow_api_key.strip()
                if provider_name == "siliconflow"
                else real_settings.dashscope_api_key.strip()
            )
            if not embedding_key:
                key_name = (
                    "SILICONFLOW_API_KEY"
                    if provider_name == "siliconflow"
                    else "DASHSCOPE_API_KEY"
                )
                raise RagEvalConfigError(
                    f"{key_name} must be set for EMBEDDING_PROVIDER={provider_name} "
                    "in --mode real"
                )
            for candidate in (
                deepseek_key,
                real_settings.siliconflow_api_key.strip(),
                real_settings.dashscope_api_key.strip(),
                real_settings.mysql_password.strip(),
            ):
                if candidate and candidate not in sensitive_values:
                    sensitive_values.append(candidate)

            if embedding_provider is not None:
                embedding_obj = embedding_provider
            else:
                try:
                    embedding_obj = build_embedding_provider(
                        real_settings, transport=embedding_transport
                    )
                except Exception as exc:
                    raise RagEvalConfigError(
                        "real embedding provider configuration failed "
                        f"({type(exc).__name__})"
                    ) from None
                owns_embedding = True
            if model_provider is not None:
                model_obj = model_provider
            else:
                try:
                    model_obj = DeepSeekProvider(
                        api_key=deepseek_key,
                        base_url=real_settings.deepseek_base_url,
                        model=DEEPSEEK_MODEL_ID,
                        thinking="disabled",
                        timeout_seconds=real_settings.deepseek_timeout_seconds,
                        max_retries=0,
                        input_price_cny_per_million=real_settings.deepseek_input_price_cny_per_million,
                        output_price_cny_per_million=real_settings.deepseek_output_price_cny_per_million,
                        transport=model_transport,
                    )
                except Exception as exc:
                    raise RagEvalConfigError(
                        f"real model provider configuration failed ({type(exc).__name__})"
                    ) from None
                owns_model = True
            answerer_info = {
                "provider": "deepseek",
                "model": real_settings.deepseek_model,
                "thinking": "disabled",
                "scripted": False,
            }
            rag_min_score = float(real_settings.rag_min_score)
            backend_kwargs = _common_backend_settings_kwargs(
                app_env="real",
                db_path=db_path,
                chroma_dir=chroma_dir,
                temp_root=temp_root,
                approval_secret=approval_secret,
                embedding_provider=real_settings.embedding_provider,
                siliconflow_api_key=real_settings.siliconflow_api_key,
                siliconflow_base_url=real_settings.siliconflow_base_url,
                siliconflow_embedding_model=real_settings.siliconflow_embedding_model,
                dashscope_api_key=real_settings.dashscope_api_key,
                dashscope_base_url=real_settings.dashscope_base_url,
                dashscope_embedding_model=real_settings.dashscope_embedding_model,
                embedding_timeout_seconds=real_settings.embedding_timeout_seconds,
                embedding_cache_max_entries=real_settings.embedding_cache_max_entries,
                deepseek_model=real_settings.deepseek_model,
                rag_min_score=rag_min_score,
            )
            resolved_settings = _build_backend_settings(**backend_kwargs)

        try:
            app = create_app(
                resolved_settings,
                rate_limiter=InMemoryRateLimiter(
                    window_seconds=resolved_settings.rate_limit_window_seconds
                ),
                model_provider=model_obj,
                embedding_provider=embedding_obj,
            )
            Base.metadata.create_all(app.state.engine)
        except Exception as exc:
            raise RagEvalConfigError(
                f"rag eval backend startup failed ({type(exc).__name__})"
            ) from None

        records: list[dict[str, Any]] = []
        with TestClient(app, raise_server_exceptions=False) as client:
            service = app.state.policy_qa_service
            for case in dataset.cases:
                records.append(
                    _evaluate_case_http(
                        case,
                        client=client,
                        service=service,
                        active_chunks=active_chunks,
                    )
                )

        execution_errors = [
            {"case_id": record["id"], "error_type": record["error_type"]}
            for record in records
            if record["result"] == "error"
        ]
        metrics = compute_rag_metrics(records)
        thresholds_met, gate_passed, gate_violations = evaluate_rag_thresholds(
            metrics, rag_gate, execution_error_count=len(execution_errors)
        )
        scripted_calls: int | None = None
        if mode == "ci":
            scripted_calls = offline_answerer.calls
        usage = _aggregate_usage(records, scripted_calls=scripted_calls)
        generated_at = datetime.now(UTC).isoformat()
        embedding_info = {
            "provider": embedding_obj.provider_name,
            "model": embedding_obj.model,
            "dimension": embedding_obj.dimension,
        }
        environment: dict[str, Any] = {
            "mode": mode,
            "runner": runner_name,
            "dataset_version": dataset.dataset_version,
            "dataset_path": _relative_dataset_path(Path(dataset_path)),
            "script": RAG_EVAL_SCRIPT,
            "policy_version": dataset.policy_version,
            "corpus_version": dataset.corpus_version,
            "n_answerable": metrics["n_answerable"],
            "n_unanswerable": metrics["n_unanswerable"],
            "n_total": metrics["n_total"],
            "embedding": embedding_info,
            "embedding_provider": embedding_info["provider"],
            "answerer": answerer_info,
            "answerer_kind": answerer_info["provider"],
            "thresholds": rag_gate.model_dump(),
            "chroma_mode": "persistent_temp",
            "database": "sqlite_temp",
            "rag_min_score": rag_min_score,
            "gateway": {"tier": "fast"},
            "gateway_tier": "fast",
            "generated_at": generated_at,
        }
        report: dict[str, Any] = {
            "schema_version": "rag-eval-1.0",
            "mode": mode,
            "generated_at": generated_at,
            "environment": environment,
            "metrics": metrics,
            "thresholds_met": thresholds_met,
            "execution_error_count": len(execution_errors),
            "execution_errors": execution_errors,
            "usage": usage,
            "cases": records,
            "gate": {
                "scope": "rag_baseline",
                "protocol_full_gate_enforced": False,
                "passed": gate_passed,
                "thresholds_met": thresholds_met,
                "violations": gate_violations,
                "execution_error_count": len(execution_errors),
                "config": {
                    "frozen": gate_config.frozen,
                    "rag": rag_gate.model_dump(),
                },
            },
        }
        scrubbed = scrub_value(report, sensitive_values)
        if not isinstance(scrubbed, dict):
            raise RagEvalConfigError("RAG report sanitization produced an invalid payload")
        markdown = scrub_text(render_rag_markdown(scrubbed), sensitive_values)
        json_text = json.dumps(scrubbed, ensure_ascii=False, indent=2) + "\n"
        assert_rag_report_safe(json_text, markdown, sensitive_values)
        json_path, md_path = write_reports(
            Path(report_dir), scrubbed, markdown=markdown
        )
        try:
            assert_rag_report_safe(
                json_path.read_text(encoding="utf-8"),
                md_path.read_text(encoding="utf-8"),
                sensitive_values,
            )
        except RagReportSecurityError:
            json_path.unlink(missing_ok=True)
            md_path.unlink(missing_ok=True)
            raise
        return scrubbed, gate_passed, json_path, md_path
    finally:
        if owns_model and isinstance(model_obj, DeepSeekProvider):
            model_obj.close()
        if owns_embedding:
            close_fn = getattr(embedding_obj, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
        shutil.rmtree(temp_root, ignore_errors=True)
