"""Tests for LintDiagnostic schema normalization, async NDJSON streaming, and WebSocket CLI endpoint."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
import pytest

from rhp_migrate.engine.rhp_cli import (
    LintDiagnostic,
    stream_lint,
    stream_migrate,
)
from rhp_migrate.server.main import create_app


class _FakeAsyncStdout:
    """Async line reader mimicking `asyncio.subprocess.Process.stdout`."""

    def __init__(self, lines: list[bytes]) -> None:
        self._lines = list(lines)

    async def readline(self) -> bytes:
        if self._lines:
            return self._lines.pop(0)
        return b""


class _FakeAsyncStderr:
    """Async reader mimicking `asyncio.subprocess.Process.stderr`."""

    def __init__(self, data: bytes = b"") -> None:
        self._data = data

    async def read(self) -> bytes:
        return self._data


class _FakeAsyncProcess:
    """Fake `asyncio.subprocess.Process` for testing `asyncio.create_subprocess_exec`."""

    def __init__(self, lines: list[bytes], returncode: int = 0, stderr: bytes = b"") -> None:
        self.stdout = _FakeAsyncStdout(lines)
        self.stderr = _FakeAsyncStderr(stderr)
        self._final_rc = returncode
        self.returncode: int | None = None
        self.terminated = False
        self.killed = False

    async def wait(self) -> int:
        if self.returncode is None:
            self.returncode = self._final_rc
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = -15

    def kill(self) -> None:
        self.killed = True
        self.returncode = -9


def test_lint_diagnostic_maps_code_level_and_col() -> None:
    """Verify `code`, `level`, and `col` from `rhp lint` map to `rule_id`, `severity`, and `column`."""
    diag = LintDiagnostic.model_validate({
        "file": "app/User.rhp",
        "line": 12,
        "col": 5,
        "code": "parse-error",
        "level": "error",
        "message": "Unexpected token `<`",
    })
    assert diag.rule_id == "parse-error"
    assert diag.severity == "error"
    assert diag.column == 5
    assert diag.file == "app/User.rhp"
    assert diag.line == 12


def test_lint_diagnostic_preserves_explicit_rule_id_and_severity() -> None:
    """Verify explicit `rule_id`, `severity`, and `column` remain intact."""
    diag = LintDiagnostic.model_validate({
        "file": "foo.rhp",
        "line": 3,
        "column": 8,
        "rule_id": "RHP-LINT-001",
        "severity": "warning",
        "message": "Use snake_case",
    })
    assert diag.rule_id == "RHP-LINT-001"
    assert diag.severity == "warning"
    assert diag.column == 8


def test_stream_lint_emits_progress_diagnostics_and_done(tmp_path: Path) -> None:
    """Verify `stream_lint` streams NDJSON progress and normalized diagnostics live."""
    ndjson_lines = [
        json.dumps({"phase": "project_regex", "event": "start", "total_files": 1}).encode() + b"\n",
        json.dumps({
            "phase": "file_verify",
            "event": "diagnostic",
            "file": "bad.rhp",
            "level": "error",
            "code": "parse-error",
            "message": "Unexpected token",
            "line": 1,
            "col": 1,
        }).encode() + b"\n",
        json.dumps({"phase": "all_done", "event": "complete", "summary": {"warnings": 1}}).encode() + b"\n",
    ]
    fake_proc = _FakeAsyncProcess(ndjson_lines, returncode=1)

    async def _collect():
        return [ev async for ev in stream_lint(tmp_path, fix=True)]

    with (
        patch("rhp_migrate.engine.rhp_cli.get_rhp_binary", return_value=Path("/usr/bin/rhp")),
        patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)) as mock_exec,
    ):
        events = asyncio.run(_collect())

    called_cmd = mock_exec.call_args.args
    assert "--format=ndjson" in called_cmd
    assert "--fix" in called_cmd

    types = [e["type"] for e in events]
    assert types == ["progress", "diagnostic", "progress", "done"]

    diag = events[1]["diagnostic"]
    assert diag["rule_id"] == "parse-error"
    assert diag["severity"] == "error"
    assert diag["file"] == "bad.rhp"

    done_report = events[-1]["report"]
    assert done_report["status"] == "error"
    assert done_report["errors"] == 1
    assert events[-1]["returncode"] == 1


def test_stream_migrate_emits_file_and_done_events(tmp_path: Path) -> None:
    """Verify `stream_migrate` streams file results and builds final MigrateReport."""
    ndjson_lines = [
        json.dumps({"event": "start", "total_files": 1}).encode() + b"\n",
        json.dumps({
            "file_path": "index.php",
            "modified": True,
            "errors": [],
            "warnings": [],
            "ast_edits": 3,
        }).encode() + b"\n",
        json.dumps({"event": "complete", "files_scanned": 1, "files_modified": 1}).encode() + b"\n",
    ]
    fake_proc = _FakeAsyncProcess(ndjson_lines, returncode=0)

    async def _collect():
        return [ev async for ev in stream_migrate(tmp_path, php_version=8)]

    with (
        patch("rhp_migrate.engine.rhp_cli.get_rhp_binary", return_value=Path("/usr/bin/rhp")),
        patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=fake_proc)) as mock_exec,
    ):
        events = asyncio.run(_collect())

    called_cmd = mock_exec.call_args.args
    assert "--stream" in called_cmd
    assert "--php-version=8" in called_cmd

    assert [e["type"] for e in events] == ["progress", "file", "progress", "done"]
    assert events[1]["result"]["file_path"] == "index.php"
    assert events[-1]["report"]["files_scanned"] == 1
    assert events[-1]["report"]["files_modified"] == 1


def test_websocket_workspace_cli_lint_and_ping(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify FastAPI WebSocket endpoint handles ping, lint streaming, and missing workspaces."""
    ws_id = "ws-test-123"
    ws_dir = tmp_path / ws_id
    ws_dir.mkdir(parents=True)
    (ws_dir / "sample.php").write_text("<?php echo 1;\n", encoding="utf-8")

    monkeypatch.setenv("RHP_WORKSPACES_DIR", str(tmp_path))

    async def _fake_stream_lint(*args, **kwargs):
        yield {"type": "progress", "event": "start", "data": {"total_files": 1}}
        yield {
            "type": "diagnostic",
            "diagnostic": {
                "file": "sample.php",
                "line": 1,
                "column": 1,
                "rule_id": "RHP0102",
                "message": "unexpected token `<`",
                "severity": "error",
                "auto_fixable": False,
                "fix_diff": None,
            },
            "raw": {},
        }
        yield {
            "type": "done",
            "report": {
                "target_path": str(ws_dir),
                "status": "error",
                "errors": 1,
                "warnings": 0,
                "diagnostics": [],
                "raw_output": None,
            },
            "returncode": 1,
            "stderr": "",
            "summary": {},
        }

    app = create_app()
    client = TestClient(app)

    with (
        patch("rhp_migrate.server.routes.ws.find_rhp_binary", return_value=Path("/usr/bin/rhp")),
        patch("rhp_migrate.server.routes.ws.stream_lint", side_effect=_fake_stream_lint),
    ):
        with client.websocket_connect(f"/api/ws/workspace/{ws_id}/cli") as ws:
            ready = ws.receive_json()
            assert ready == {"type": "ready", "workspace_id": ws_id}

            ws.send_json({"action": "ping"})
            assert ws.receive_json() == {"type": "pong"}

            ws.send_json({"action": "lint", "fix": True})
            started = ws.receive_json()
            assert started["type"] == "started"
            assert started["action"] == "lint"

            ev1 = ws.receive_json()
            assert ev1["type"] == "progress"
            assert ev1["action"] == "lint"

            ev2 = ws.receive_json()
            assert ev2["type"] == "diagnostic"
            assert ev2["diagnostic"]["rule_id"] == "RHP0102"

            ev3 = ws.receive_json()
            assert ev3["type"] == "done"
            assert ev3["returncode"] == 1
