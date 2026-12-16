from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "infra" / "docker-compose.yml"
BACKEND_DOCKERFILE = REPO_ROOT / "backend" / "Dockerfile"
FIXTURE_DOCKERFILE = REPO_ROOT / "fixture" / "Dockerfile"
FRONTEND_DOCKERFILE = REPO_ROOT / "frontend" / "Dockerfile"
FRONTEND_DOCKERIGNORE = REPO_ROOT / "frontend" / ".dockerignore"
FRONTEND_NGINX = REPO_ROOT / "frontend" / "nginx.conf"
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
ENV_EXAMPLE = REPO_ROOT / ".env.example"


def _load_compose() -> dict[str, Any]:
    loaded = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


def test_compose_full_stack_services_default_and_loopback_only() -> None:
    compose = _load_compose()
    services = compose["services"]
    assert set(services) == {"mysql", "redis", "chroma", "fixture", "backend", "frontend"}

    chroma = services["chroma"]
    assert chroma["image"] == "chromadb/chroma:1.5.9"
    assert "profiles" not in chroma
    assert chroma["ports"] == ["127.0.0.1:${CHROMA_PORT:-8001}:8000"]
    assert chroma["volumes"] == ["chroma_data:/data"]
    chroma_health = " ".join(str(part) for part in chroma["healthcheck"]["test"])
    assert "/api/v2/heartbeat" in chroma_health
    assert "nanosecond heartbeat" in chroma_health
    assert "interval" in chroma["healthcheck"]
    assert "timeout" in chroma["healthcheck"]
    assert "retries" in chroma["healthcheck"]
    assert "start_period" in chroma["healthcheck"]

    assert "profiles" not in services["fixture"]
    assert "profiles" not in services["backend"]

    for name, service in services.items():
        ports = service.get("ports") or []
        assert ports, f"{name} should publish a loopback port"
        for mapping in ports:
            assert str(mapping).startswith("127.0.0.1:"), f"{name} port is not loopback-only"
        assert service.get("healthcheck", {}).get("test"), f"{name} needs a healthcheck"

    assert services["mysql"]["image"] == "mysql:8.4"
    assert services["mysql"]["volumes"][0] == "mysql_data:/var/lib/mysql"
    assert services["redis"]["image"] == "redis:7-alpine"
    assert set(compose["volumes"]) == {"mysql_data", "chroma_data"}
    assert services["frontend"]["ports"] == ["127.0.0.1:${FRONTEND_PORT:-5173}:80"]


def test_compose_backend_chroma_http_wiring_and_offline_defaults() -> None:
    services = _load_compose()["services"]
    backend = services["backend"]
    fixture = services["fixture"]

    for dependency in ("mysql", "redis", "fixture", "chroma"):
        assert backend["depends_on"][dependency] == {"condition": "service_healthy"}
    assert services["frontend"]["depends_on"]["backend"] == {"condition": "service_healthy"}

    env = backend["environment"]
    assert env["CHROMA_MODE"] == "http"
    assert env["CHROMA_HOST"] == "chroma"
    assert str(env["CHROMA_PORT"]) == "8000"
    assert env["FIXTURE_BASE_URL"] == "http://fixture:8100"
    assert env["EVAL_REPORTS_DIR"] == "/app/data/eval-reports"
    assert env["EMBEDDING_PROVIDER"] == "${EMBEDDING_PROVIDER:-fake}"
    assert env["DEEPSEEK_API_KEY"] == "${DEEPSEEK_API_KEY:-}"
    assert env["SILICONFLOW_API_KEY"] == "${SILICONFLOW_API_KEY:-}"
    assert env["DASHSCOPE_API_KEY"] == "${DASHSCOPE_API_KEY:-}"
    assert env["DEEPSEEK_MODEL"] == "${DEEPSEEK_MODEL:-deepseek-flash}"
    assert env["RAG_MIN_SCORE"] == "${RAG_MIN_SCORE:-0.25}"
    assert env["AUTOMATION_EVENT_SINK"] == "${AUTOMATION_EVENT_SINK:-null}"
    assert "alembic upgrade head" in " ".join(str(part) for part in backend["command"])

    assert fixture["environment"]["FIXTURE_DEV_MODE"] == "false"
    shared_signing = "${APPROVAL_SIGNING_SECRET:-dev-only-approval-secret-change-me}"
    assert fixture["environment"]["FIXTURE_APPROVAL_SECRET"] == shared_signing
    assert env["APPROVAL_SIGNING_SECRET"] == shared_signing
    assert fixture["environment"]["FIXTURE_ADMIN_TOKEN"] == "${FIXTURE_ADMIN_TOKEN:-dev-only-change-me}"
    assert env["FIXTURE_ADMIN_TOKEN"] == "${FIXTURE_ADMIN_TOKEN:-dev-only-change-me}"


def test_frontend_nginx_serves_spa_and_proxies_api_sse_and_healthz() -> None:
    nginx = FRONTEND_NGINX.read_text(encoding="utf-8")

    api_match = re.search(r"location /api/ \{(?P<body>.*?)\n    \}", nginx, re.S)
    assert api_match is not None
    api_block = api_match.group("body")
    assert "proxy_pass http://backend:8000;" in api_block
    assert "proxy_pass http://backend:8000/;" not in api_block
    assert "proxy_http_version 1.1;" in api_block
    assert 'proxy_set_header Host $host;' in api_block
    assert 'proxy_set_header X-Real-IP $remote_addr;' in api_block
    assert 'proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;' in api_block
    assert 'proxy_set_header Connection "";' in api_block
    assert "proxy_buffering off;" in api_block
    assert "proxy_cache off;" in api_block
    read_timeout = re.search(r"proxy_read_timeout\s+(\d+)s;", api_block)
    send_timeout = re.search(r"proxy_send_timeout\s+(\d+)s;", api_block)
    assert read_timeout is not None and int(read_timeout.group(1)) >= 120
    assert send_timeout is not None and int(send_timeout.group(1)) >= 120

    health_match = re.search(r"location = /healthz \{(?P<body>.*?)\n    \}", nginx, re.S)
    assert health_match is not None
    assert "proxy_pass http://backend:8000/healthz;" in health_match.group("body")
    assert "try_files $uri $uri/ /index.html;" in nginx


def test_backend_dockerfile_installs_chromium_for_non_root_runtime() -> None:
    dockerfile = BACKEND_DOCKERFILE.read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in dockerfile
    assert "uv sync --frozen --no-dev" in dockerfile
    assert "PLAYWRIGHT_BROWSERS_PATH=/ms-playwright" in dockerfile  # pragma: allowlist secret
    assert "/opt/venv/bin/playwright install --with-deps chromium" in dockerfile
    assert "rm -rf /var/lib/apt/lists/*" in dockerfile
    assert "chmod -R a+rX /ms-playwright" in dockerfile
    assert "USER appuser" in dockerfile
    assert "useradd" in dockerfile

    fixture_dockerfile = FIXTURE_DOCKERFILE.read_text(encoding="utf-8")
    assert "playwright install" not in fixture_dockerfile
    assert "--with-deps" not in fixture_dockerfile
    assert "USER appuser" in fixture_dockerfile


def test_frontend_dockerfile_builds_with_node_and_serves_with_nginx() -> None:
    dockerfile = FRONTEND_DOCKERFILE.read_text(encoding="utf-8")
    assert "FROM node:24-alpine AS build" in dockerfile
    assert "RUN npm ci" in dockerfile
    assert "RUN npm run build" in dockerfile
    assert "FROM nginx:1.27-alpine" in dockerfile
    assert "COPY nginx.conf /etc/nginx/conf.d/default.conf" in dockerfile
    assert "COPY --from=build /app/dist /usr/share/nginx/html" in dockerfile
    assert "EXPOSE 80" in dockerfile

    dockerignore = FRONTEND_DOCKERIGNORE.read_text(encoding="utf-8").splitlines()
    for required in ("node_modules", "dist", ".vite", "coverage"):
        assert required in dockerignore


def test_ci_workflow_runs_eval_with_rag_report_and_builds_frontend() -> None:
    workflow = yaml.safe_load(CI_WORKFLOW.read_text(encoding="utf-8"))
    jobs = workflow["jobs"]
    for job_name in (
        "lint-type-unit",
        "backend",
        "mysql-integration",
        "eval-ci",
        "docker-build",
        "frontend",
        "secret-scan",
    ):
        assert job_name in jobs

    eval_steps = jobs["eval-ci"]["steps"]
    eval_runs = [str(step.get("run", "")) for step in eval_steps]
    rag_index = next(
        i for i, cmd in enumerate(eval_runs) if "eval.run_rag_eval --mode ci" in cmd
    )
    main_index = next(
        i
        for i, cmd in enumerate(eval_runs)
        if "eval.run_eval --mode ci" in cmd and "--rag-report" in cmd
    )
    assert rag_index < main_index
    assert "--report-dir data/eval-reports/rag-ci" in eval_runs[rag_index]
    assert "--report-dir data/eval-reports/ci" in eval_runs[main_index]
    assert "--rag-report data/eval-reports/rag-ci/report.json" in eval_runs[main_index]
    assert any("total_runs" in cmd and "passed_runs" in cmd and "gate" in cmd for cmd in eval_runs)

    upload_steps = [step for step in eval_steps if "upload-artifact" in str(step.get("uses", ""))]
    assert upload_steps
    upload_paths = "\n".join(str(step["with"]["path"]) for step in upload_steps)
    assert "data/eval-reports/ci" in upload_paths
    assert "data/eval-reports/rag-ci" in upload_paths

    docker_runs = [str(step.get("run", "")) for step in jobs["docker-build"]["steps"]]
    assert any("frontend/Dockerfile" in cmd and "frontend" in cmd for cmd in docker_runs)
    assert any("infra/docker-compose.yml config --quiet" in cmd for cmd in docker_runs)

    env_example = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "FRONTEND_PORT=5173" in env_example
    assert "CHROMA_PORT=8001" in env_example
