from __future__ import annotations

import ast
from pathlib import Path

from backend.agent.scripted import (
    ScriptedProcurementAgent,
    SubmitFailureAction,
    build_draft_plan,
    classify_submit_failure,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"


def test_scripted_agent_builds_draft_plan_with_defaults() -> None:
    agent = ScriptedProcurementAgent()
    plan = agent.plan_draft(
        merchant_id="northshop",
        sku="NS-A1",
        qty=1,
        shipping={
            "recipient": "张三",
            "phone": "13800001234",
            "address": "合成地址 1 号",
        },
        invoice={"type": "personal", "title": "张三"},
    )
    assert plan["merchant_id"] == "northshop"
    assert plan["sku"] == "NS-A1"
    assert plan["qty"] == 1
    assert plan["shipping"]["method"] == "standard"
    assert plan["invoice"] == {"type": "personal", "title": "张三", "tax_id": ""}
    direct = build_draft_plan(
        merchant_id="starmall",
        sku="SM-L7",
        qty=2,
        shipping={
            "recipient": "李四",
            "phone": "13900001234",
            "address": "另一地址",
            "method": "express",
        },
        invoice={"type": "company", "title": "示例公司", "tax_id": "TAX-1"},
    )
    assert direct["qty"] == 2
    assert direct["shipping"]["method"] == "express"
    assert direct["invoice"]["tax_id"] == "TAX-1"


def test_scripted_agent_classifies_submit_failures() -> None:
    assert classify_submit_failure(409, "price_changed") is SubmitFailureAction.MARK_STALE
    assert (
        classify_submit_failure(409, "quote_version_mismatch")
        is SubmitFailureAction.MARK_STALE
    )
    assert (
        classify_submit_failure(504, "submit_timeout_after_commit")
        is SubmitFailureAction.RECONCILE
    )
    assert classify_submit_failure(403, "invalid_approval_token") is SubmitFailureAction.FAIL
    assert classify_submit_failure(403, "approval_token_expired") is SubmitFailureAction.FAIL
    assert classify_submit_failure(409, "approval_token_used") is SubmitFailureAction.FAIL
    assert classify_submit_failure(409, "idempotency_conflict") is SubmitFailureAction.FAIL


def _iter_backend_python_files() -> list[Path]:
    return sorted(BACKEND_ROOT.rglob("*.py"))


def test_backend_does_not_import_fixture_eval_or_forbidden_runtime_packages() -> None:
    forbidden_roots = {
        "fixture",
        "eval",
        "openai",
        "anthropic",
        "langchain",
        "mcp",
        "n8n",
        "sentence_transformers",
    }
    approved_runtime_packages = {"langgraph", "playwright", "langchain_core"}
    violations: list[str] = []
    for path in _iter_backend_python_files():
        relative = path.relative_to(BACKEND_ROOT).parts
        layer = relative[0] if relative else ""
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
            for module in modules:
                root = module.split(".")[0]
                if root in forbidden_roots:
                    violations.append(f"{path.relative_to(REPO_ROOT)} imports {module}")
                elif root == "chromadb" and layer != "rag":
                    violations.append(
                        f"{path.relative_to(REPO_ROOT)} ({layer}) imports approved runtime "
                        f"package {module} outside rag"
                    )
                elif root in approved_runtime_packages and layer not in {"agent", "model"}:
                    violations.append(
                        f"{path.relative_to(REPO_ROOT)} ({layer}) imports approved runtime "
                        f"package {module} outside agent/model"
                    )
    assert violations == []


def test_backend_layering_app_does_not_import_from_agent_and_agent_does_not_import_app() -> None:
    violations: list[str] = []
    for path in _iter_backend_python_files():
        relative = path.relative_to(BACKEND_ROOT).parts
        if len(relative) < 2:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
            for module in modules:
                if relative[0] == "agent" and module.startswith("backend.app"):
                    violations.append(
                        f"{path.relative_to(REPO_ROOT)} (agent) imports {module}"
                    )
                if relative[0] == "model" and (
                    module.startswith("backend.app")
                    or module.startswith("backend.agent")
                    or module.startswith("backend.integrations")
                ):
                    violations.append(
                        f"{path.relative_to(REPO_ROOT)} (model) imports {module}"
                    )
                if relative[0] == "gateway" and (
                    module.startswith("backend.app")
                    or module.startswith("backend.agent")
                    or module.startswith("backend.integrations")
                ):
                    violations.append(
                        f"{path.relative_to(REPO_ROOT)} (gateway) imports {module}"
                    )
    assert violations == []


def test_backend_model_rag_and_gateway_foundations_exist() -> None:
    model_files = {path.name for path in (BACKEND_ROOT / "model").rglob("*.py")}
    assert {"__init__.py", "provider.py", "fake.py", "embedding.py"} <= model_files
    assert (BACKEND_ROOT / "agent" / "policies" / "policy_v1.json").is_file()
    rag_files = {
        path.relative_to(BACKEND_ROOT / "rag").as_posix()
        for path in (BACKEND_ROOT / "rag").rglob("*")
        if path.is_file()
    }
    assert {
        "corpus.py",
        "chunking.py",
        "citations.py",
        "vector_store.py",
        "ingestion.py",
        "retrieval.py",
        "metadata.py",
        "qa.py",
        "corpus/policy_v1.json",
        "corpus/product_catalog_v1.json",
    } <= rag_files
    gateway_files = {path.name for path in (BACKEND_ROOT / "gateway").rglob("*.py")}
    assert {
        "__init__.py",
        "tiers.py",
        "types.py",
        "ledger.py",
        "layer.py",
    } <= gateway_files
    app_files = {path.name for path in (BACKEND_ROOT / "app").rglob("*.py")}
    assert {"usage_ledger.py", "model_gateway.py"} <= app_files
    migrations = {
        path.name
        for path in (BACKEND_ROOT / "migrations" / "versions").glob("*.py")
    }
    assert "0004_usage_ledger.py" in migrations
