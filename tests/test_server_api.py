"""Comprehensive test suite for rhp-migrate-ai FastAPI backend with BYOK LiteLLM support."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import zipfile
import pytest
from fastapi.testclient import TestClient

from rhp_migrate.server.byok import (
    BYOKCredentials,
    create_runner_from_byok,
    resolve_litellm_model,
)
from rhp_migrate.server.main import app

client = TestClient(app)


# ---------------------------------------------------------------------------
# BYOK LiteLLM Unit Tests
# ---------------------------------------------------------------------------

def test_resolve_litellm_model():
    """Verify provider prefixing conventions for LiteLLM."""
    assert resolve_litellm_model("gemini", "gemini-2.5-pro") == "gemini/gemini-2.5-pro"
    assert resolve_litellm_model("gemini", "") == "gemini/gemini-2.5-pro"
    assert resolve_litellm_model("anthropic", "claude-3-7-sonnet") == "anthropic/claude-3-7-sonnet"
    assert resolve_litellm_model("openai", "gpt-4o") == "gpt-4o"
    assert resolve_litellm_model("deepseek", "deepseek-chat") == "deepseek/deepseek-chat"
    assert resolve_litellm_model("ollama", "llama3") == "ollama/llama3"
    # Pre-formatted model name preserves original format
    assert resolve_litellm_model("gemini", "gemini/gemini-2.5-flash") == "gemini/gemini-2.5-flash"


def test_create_runner_from_byok_mock():
    """Verify creating an LLMRunner with mock BYOK credentials."""
    creds = BYOKCredentials(provider="mock", model_name="mock-model")
    runner = create_runner_from_byok(creds)
    assert runner.client.provider_name == "mock"

    res = runner.migrate_unit(unit_identifier="test", code="<?php function a() {}")
    assert res.result.unit_identifier == "MockUnit"


# ---------------------------------------------------------------------------
# Health & Root Endpoints
# ---------------------------------------------------------------------------

def test_root_endpoint():
    resp = client.get("/")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "running"
    assert data["name"] == "rhp-migrate-ai API"


def test_health_check_endpoint():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["service"] == "rhp-migrate-ai"


# ---------------------------------------------------------------------------
# POST /api/analyze Endpoints
# ---------------------------------------------------------------------------

def test_analyze_code_snippet():
    """Test AST readiness analysis on a raw PHP snippet."""
    payload = {
        "code": "<?php function add($a, $b) { return $a + $b; }",
        "file_name": "Calculator.php",
    }
    resp = client.post("/api/analyze", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_files"] == 1
    assert data["overall_readiness"] > 0
    assert "Calculator.php" in data["file_reports"]
    rep = data["file_reports"]["Calculator.php"]
    assert rep["untyped_param_count"] == 2
    assert "add" in rep["functions"]


def test_analyze_in_memory_files():
    """Test AST readiness analysis across a dictionary of in-memory files."""
    payload = {
        "files": {
            "app/Services/UserService.php": "<?php namespace App\\Services; class UserService { public function find(int $id): array { return []; } }",
            "app/Controllers/UserController.php": "<?php namespace App\\Controllers; use App\\Services\\UserService; class UserController { private UserService $service; }",
        }
    }
    resp = client.post("/api/analyze", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_files"] == 2
    assert len(data["migration_order"]) == 2
    # UserService has no dependencies, so it should come first in topological order
    assert "UserService.php" in data["migration_order"][0]


def test_analyze_zip_upload():
    """Test AST readiness analysis on an uploaded ZIP archive."""
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("app/Models/User.php", "<?php class User { public string $name; }")
        z.writestr("app/Helpers/str.php", "<?php function str_upper(string $s): string { return strtoupper($s); }")

    zip_buffer.seek(0)
    files = {"file": ("project.zip", zip_buffer, "application/zip")}
    resp = client.post("/api/analyze", files=files)
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_files"] == 2
    assert data["overall_readiness"] >= 0.9


def test_analyze_empty_request_fails():
    """Verify bad request when no input is provided."""
    resp = client.post("/api/analyze", json={})
    assert resp.status_code == 400


# ---------------------------------------------------------------------------
# POST /api/migrate/file Endpoint
# ---------------------------------------------------------------------------

def test_migrate_file_byok_mock():
    """Test synchronous file migration with BYOK mock headers."""
    payload = {
        "file_path": "app/Services/PaymentService.php",
        "code": "<?php\n\nfunction charge($amount, $token) {\n    return true;\n}\n",
        "php_version": "8.2",
        "run_critic": True,
    }
    headers = {
        "x-provider": "mock",
        "x-model-name": "mock-model",
        "x-api-key": "test-key-123",
    }
    resp = client.post("/api/migrate/file", json=payload, headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["file_path"] == "app/Services/PaymentService.php"
    assert "final_code" in data
    assert data["is_valid"] is True
    assert data["critic_report"] is not None
    assert "stats" in data
    assert data["stats"]["model"] == "mock-model"


# ---------------------------------------------------------------------------
# POST /api/migrate/stream SSE Endpoint
# ---------------------------------------------------------------------------

def test_migrate_stream_sse_events():
    """Test Server-Sent Events (SSE) streaming through all 5 migration stages."""
    payload = {
        "file_path": "app/Utils/Math.php",
        "code": "<?php\nfunction multiply($x, $y) {\n    return $x * $y;\n}\n",
        "run_critic": True,
    }
    headers = {
        "x-provider": "mock",
        "x-model-name": "mock-model",
        "x-api-key": "sk-mock-key",
    }

    with client.stream("POST", "/api/migrate/stream", json=payload, headers=headers) as stream:
        assert stream.status_code == 200
        assert "text/event-stream" in stream.headers["content-type"]

        events: list[tuple[str, dict]] = []
        current_event = None

        for line in stream.iter_lines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("event: "):
                current_event = line.replace("event: ", "").strip()
            elif line.startswith("data: ") and current_event:
                raw_json = line.replace("data: ", "").strip()
                parsed_data = json.loads(raw_json)
                events.append((current_event, parsed_data))
                current_event = None

        event_names = [ev[0] for ev in events]

        # Verify all required stages were emitted in sequence:
        # AST parsing -> initial RHP draft -> compiler check -> critic reflection -> final verified RHP code
        assert "ast_parsing" in event_names
        assert "initial_rhp_draft" in event_names
        assert "compiler_check" in event_names
        assert "critic_reflection" in event_names
        assert "final_code" in event_names
        assert "done" in event_names

        # Verify new typed SSE schema events
        assert "status" in event_names
        assert "code_chunk" in event_names
        assert "complete" in event_names
        assert "diagnostic" in event_names

        # Verify status steps sequence
        status_steps = [data["step"] for name, data in events if name == "status"]
        assert "analyzing" in status_steps
        assert "transpiling" in status_steps
        assert "compiling" in status_steps
        assert "done" in status_steps

        # Verify code_chunk payloads
        code_chunks = [data["chunk"] for name, data in events if name == "code_chunk"]
        assert len(code_chunks) > 0
        reconstructed = "".join(code_chunks)
        assert len(reconstructed) > 0

        # Verify complete event schema
        complete_events = [data for name, data in events if name == "complete"]
        assert len(complete_events) == 1
        assert "final_code" in complete_events[0]
        assert "verified" in complete_events[0]
        assert complete_events[0]["verified"] is True

        # Check final_code event payload
        final_code_events = [data for name, data in events if name == "final_code"]
        assert len(final_code_events) > 0
        final_data = final_code_events[0]["data"]
        assert "final_code" in final_data
        assert final_data["is_verified"] is True


def test_migrate_stream_diagnostic_compiler_error():
    """Verify diagnostic event emits typed line, col, message on syntax or type defects."""
    payload = {
        "file_path": "app/Broken.php",
        # Code that creates a syntax defect in deterministic parsing
        "code": "<?php\nfunction broken($a) {\n    return eval($a);\n}\n",
        "run_critic": True,
        "max_retries": 1,
    }
    headers = {
        "x-provider": "mock",
        "x-model-name": "mock-model",
        "x-api-key": "sk-mock-key",
    }

    with client.stream("POST", "/api/migrate/stream", json=payload, headers=headers) as stream:
        assert stream.status_code == 200
        events: list[tuple[str, dict]] = []
        current_event = None

        for line in stream.iter_lines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("event: "):
                current_event = line.replace("event: ", "").strip()
            elif line.startswith("data: ") and current_event:
                raw_json = line.replace("data: ", "").strip()
                events.append((current_event, json.loads(raw_json)))
                current_event = None

        diag_events = [data for name, data in events if name == "diagnostic"]
        assert len(diag_events) >= 1
        for diag in diag_events:
            assert "errors" in diag
            for err in diag["errors"]:
                assert "line" in err
                assert "col" in err
                assert "message" in err


# ---------------------------------------------------------------------------
# Rules & Learnings Endpoints
# ---------------------------------------------------------------------------

def test_rules_learnings_crud(monkeypatch, tmp_path):
    """Test reading, updating, and appending to learnings.md."""
    test_learnings = tmp_path / "learnings.md"
    test_learnings.write_text("# Test Learnings\nInitial content\n", encoding="utf-8")

    monkeypatch.setattr("rhp_migrate.server.routes.rules.get_learnings_path", lambda: test_learnings)

    # 1. GET
    resp = client.get("/api/rules/learnings")
    assert resp.status_code == 200
    data = resp.json()
    assert data["exists"] is True
    assert "Initial content" in data["content"]

    # 2. PUT (Overwrite)
    new_content = "# Overwritten Learnings\nUpdated text\n"
    put_resp = client.put("/api/rules/learnings", json={"content": new_content})
    assert put_resp.status_code == 200
    assert test_learnings.read_text(encoding="utf-8") == new_content

    # 3. POST (Append structured entry)
    post_resp = client.post(
        "/api/rules/learnings",
        json={"title": "Test Insight", "content": "- **Finding**: Working as expected"},
    )
    assert post_resp.status_code == 200
    content_after = test_learnings.read_text(encoding="utf-8")
    assert "### [" in content_after
    assert "Test Insight" in content_after
    assert "Working as expected" in content_after


def test_rules_context_crud(monkeypatch, tmp_path):
    """Test reading, updating, and appending to context.md."""
    test_context = tmp_path / "context.md"
    test_context.write_text("# RHP Context\nRules here\n", encoding="utf-8")

    monkeypatch.setattr("rhp_migrate.server.routes.rules.get_context_path", lambda: test_context)

    # 1. GET
    resp = client.get("/api/rules/context")
    assert resp.status_code == 200
    data = resp.json()
    assert "Rules here" in data["content"]

    # 2. PUT
    new_content = "# Updated Context\nStrict types everywhere\n"
    put_resp = client.put("/api/rules/context", json={"content": new_content})
    assert put_resp.status_code == 200
    assert test_context.read_text(encoding="utf-8") == new_content

    # 3. POST (Append section)
    post_resp = client.post(
        "/api/rules/context",
        json={"title": "Array Conversions", "content": "Always convert to dict or list"},
    )
    assert post_resp.status_code == 200
    after = test_context.read_text(encoding="utf-8")
    assert "## Array Conversions" in after
    assert "Always convert to dict or list" in after


def test_pending_proposals_and_approve(monkeypatch, tmp_path):
    """Test fetching and approving pending context proposals."""
    feedback_dir = tmp_path / ".rhp" / "feedback"
    feedback_dir.mkdir(parents=True)
    pending_file = feedback_dir / "pending_context.md"
    pending_content = (
        "<!-- PENDING-CONTEXT-START id=prop123 file=app/User.php php=8.2 -->\n"
        "### [PROPOSAL] Array to Dict\nUse dict<string, mixed>\n"
        "<!-- PENDING-CONTEXT-END id=prop123 -->\n"
    )
    pending_file.write_text(pending_content, encoding="utf-8")

    test_context = tmp_path / "context.md"
    test_context.write_text("# Initial Context\n", encoding="utf-8")

    monkeypatch.setattr("rhp_migrate.server.routes.rules.find_workspace_root", lambda: tmp_path)
    monkeypatch.setattr("rhp_migrate.server.routes.rules.get_context_path", lambda: test_context)

    # GET pending
    resp = client.get("/api/rules/pending")
    assert resp.status_code == 200
    data = resp.json()
    assert data["count"] == 1
    assert data["proposals"][0]["id"] == "prop123"

    # POST approve
    approve_resp = client.post("/api/rules/context/approve")
    assert approve_resp.status_code == 200
    assert "Successfully approved and merged 1 proposal" in approve_resp.json()["message"]

    # Pending file should now be empty and context.md updated
    assert pending_file.read_text(encoding="utf-8") == ""
    assert "Array to Dict" in test_context.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# Workspace Endpoints in Server API
# ---------------------------------------------------------------------------

def test_server_workspace_lifecycle_api(monkeypatch, tmp_path):
    """Test workspace upload, tree navigation, and file retrieval via main app client."""
    from rhp_migrate.server.workspace import workspace_manager

    workspaces_dir = tmp_path / "server_test_workspaces"
    monkeypatch.setenv("RHP_WORKSPACES_DIR", str(workspaces_dir))
    workspace_manager.base_dir = workspaces_dir

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("app/Http/Controllers/OrderController.php", "<?php class OrderController extends Controller {}")
        zf.writestr("app/Models/Order.php", "<?php class Order extends Model {}")
        zf.writestr("vendor/autoload.php", "<?php")
        zf.writestr(".env", "APP_ENV=local")

    # 1. Upload zip
    files = {"file": ("repo.zip", buf.getvalue(), "application/zip")}
    upload_res = client.post("/api/workspace/upload-zip", files=files)
    assert upload_res.status_code == 200
    ws_id = upload_res.json()["workspace_id"]

    # 2. Get tree
    tree_res = client.get(f"/api/workspace/{ws_id}/tree")
    assert tree_res.status_code == 200
    tree_data = tree_res.json()
    assert tree_data["total_files"] == 2  # vendor and .env filtered out

    # 3. Get file content
    file_res = client.get(
        f"/api/workspace/{ws_id}/file",
        params={"path": "app/Http/Controllers/OrderController.php"},
    )
    assert file_res.status_code == 200
    assert "OrderController extends Controller" in file_res.json()["content"]
    assert file_res.json()["classification"] == "Controller"


def test_resolve_migrated_path(tmp_path) -> None:
    """Verify _resolve_migrated_path resolves .php/.blade.php renamed to .rhp."""
    from rhp_migrate.server.routes.migrate import _resolve_migrated_path

    # Regular .php renamed to .rhp
    php_file = tmp_path / "ViewBlockPreferences.php"
    rhp_file = tmp_path / "ViewBlockPreferences.rhp"
    rhp_file.write_text("<?rhp\n", encoding="utf-8")
    assert _resolve_migrated_path(php_file) == rhp_file

    # Blade .blade.php renamed to .blade.rhp
    blade_php = tmp_path / "index.blade.php"
    blade_rhp = tmp_path / "index.blade.rhp"
    blade_rhp.write_text("{{ $x }}\n", encoding="utf-8")
    assert _resolve_migrated_path(blade_php) == blade_rhp

    # Existing .php stays .php
    existing_php = tmp_path / "Unchanged.php"
    existing_php.write_text("<?php\n", encoding="utf-8")
    assert _resolve_migrated_path(existing_php) == existing_php


def test_report_issue_api(monkeypatch, tmp_path) -> None:
    """Verify /api/issues/report persists Markdown + JSON reports and returns a GitHub link."""
    issues_dir = tmp_path / "issues"
    monkeypatch.setenv("RHP_ISSUES_DIR", str(issues_dir))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("RHP_GITHUB_TOKEN", raising=False)

    payload = {
        "title": "Unclear diagnostic in 3. rhp lint (RHP-LINT)",
        "user_note": "No file path or message was displayed.",
        "workspace_id": "ws-123",
        "step_number": 3,
        "step_title": "3. rhp lint",
        "command": "rhp lint . --format=json --fix",
        "exit_code_text": "1 (1 files)",
        "file_path": "",
        "diagnostic": {"code": "RHP-LINT", "line": 1, "column": 1, "severity": "warning", "message": ""},
        "logs": ["Linted project: 1 diagnostic(s) reported.", "  [WARNING] :1:1 (RHP-LINT)"],
        "raw_output": "{\"status\": \"warning\"}",
    }

    res = client.post("/api/issues/report", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "saved"
    assert data["issue_id"].startswith("issue-")
    assert "Unclear diagnostic in 3. rhp lint" in data["markdown"]
    assert "No file path or message was displayed." in data["markdown"]
    assert data["github_new_issue_url"].startswith("https://github.com/vuenice/rhp-migrate-ai/issues/new?")

    md_file = Path(data["markdown_path"])
    json_file = Path(data["json_path"])
    assert md_file.is_file()
    assert json_file.is_file()
    assert "RHP-LINT" in json_file.read_text(encoding="utf-8")

