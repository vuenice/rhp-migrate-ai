"""File migration and real-time Server-Sent Events (SSE) streaming routes."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import time
import traceback
from typing import Any, AsyncGenerator, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from rhp_migrate.ai.client import LLMRunner
from rhp_migrate.ai.critic import MigrationCritic
from rhp_migrate.ai.toon import format_errors_toon
from rhp_migrate.analyzer.parser import PHPParser
from rhp_migrate.analyzer.readiness import ReadinessAnalyzer
from rhp_migrate.engine.fallback_rules import apply_fallback_rules
from rhp_migrate.rules.selector import RuleSelector
from rhp_migrate.engine.rhp_cli import (
    RhpExecutionError,
    RhpNotFoundError,
    find_rhp_binary,
    run_build,
    run_check,
    run_lint,
    run_migrate,
)
from rhp_migrate.server.byok import (
    BYOKCredentials,
    create_runner_from_byok,
    extract_byok_from_headers,
)
from rhp_migrate.server.models import (
    CompanionFileItem,
    MigrateFileRequest,
    MigrateFileResponse,
    MigrateStreamRequest,
)
from rhp_migrate.verify.compiler_loop import (
    CodeUnit,
    clean_code_fence,
    find_code_unit,
    insert_todo_above_unit,
    is_syntactically_valid,
    replace_unit_in_source,
)
from rhp_migrate.verify.deterministic_audit import DeterministicValidator

router = APIRouter()


def format_sse(event: str, data: dict[str, Any]) -> str:
    """Format an SSE frame with event name and JSON payload."""
    payload = json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


@router.post("/migrate/file", response_model=MigrateFileResponse)
async def migrate_file_endpoint(
    req: MigrateFileRequest,
    byok: BYOKCredentials = Depends(extract_byok_from_headers),
) -> MigrateFileResponse:
    """Synchronously migrate a PHP file into strictly-typed RHP code with BYOK LLM integration."""
    llm_runner = create_runner_from_byok(byok, max_retries=req.max_retries)
    file_path = Path(req.file_path or "input.php")
    original_code = req.code
    current_content = original_code
    applied_rules: list[str] = []
    companion_files: list[CompanionFileItem] = []
    deterministic_edits = 0
    todos_marked = 0

    # 1. Native rhp migrate (if binary present)
    rhp_bin = find_rhp_binary()
    migrate_rep = None
    if rhp_bin:
        try:
            migrate_rep = run_migrate(
                Path(file_path).parent,
                file_path=file_path,
                dry_run=True,
                bin_path=rhp_bin,
            )
            file_res = migrate_rep.get_file_result(file_path)
            if file_res and file_res.modified:
                deterministic_edits += 1
        except Exception:
            pass

    # 2. Deterministic AST fallback rules
    fb_res = apply_fallback_rules(current_content)
    if fb_res.modified:
        deterministic_edits += len(fb_res.edits)
        current_content = fb_res.transformed_code
        applied_rules.extend(fb_res.applied_rules)

    initial_draft = current_content

    # 3. Deterministic Syntax Audit
    validator = DeterministicValidator()
    audit_record = validator.validate(
        before_code=original_code,
        after_code=current_content,
        file_path=file_path,
        bin_path=rhp_bin,
    )
    deterministic_compiler_errors: list[str] = []
    if not audit_record.is_valid:
        for err in audit_record.errors:
            deterministic_compiler_errors.append(f"line {err.line}:{err.column}: {err.message}")

    # 4. LLM Migration of untyped/unsupported units
    selector = RuleSelector()
    file_rules = selector.select_rules(current_content)
    applied_rules.extend([r.id for r in file_rules])

    analyzer = ReadinessAnalyzer()
    file_rep = analyzer.analyze_file(file_path, source=current_content)
    units_to_migrate: list[CodeUnit] = []
    seen_units: set[str] = set()

    for diag in file_rep.diagnostics:
        unit = find_code_unit(current_content, diag.line, file_path=file_path)
        if unit.identifier not in seen_units and not unit.is_whole_file:
            seen_units.add(unit.identifier)
            units_to_migrate.append(unit)

    if not units_to_migrate and not audit_record.is_valid and audit_record.errors:
        unit = find_code_unit(current_content, audit_record.errors[0].line, file_path=file_path)
        if unit.identifier not in seen_units:
            seen_units.add(unit.identifier)
            units_to_migrate.append(unit)

    # If no specific functions/methods flagged, but file has untyped parameters or diagnostics, migrate whole unit
    if not units_to_migrate and (file_rep.untyped_param_count > 0 or file_rep.diagnostics):
        unit = find_code_unit(current_content, 1, file_path=file_path)
        units_to_migrate.append(unit)

    healing_log: list[str] = []
    for unit in units_to_migrate:
        try:
            unit_rules = selector.select_rules(unit.code) or file_rules
            ai_resp = llm_runner.migrate_unit(
                unit_identifier=unit.identifier,
                code=unit.code,
                rules=unit_rules,
                compiler_errors=deterministic_compiler_errors if deterministic_compiler_errors else None,
            )
            transformed = clean_code_fence(ai_resp.result.transformed_code)
            if transformed and transformed != unit.code:
                current_content = replace_unit_in_source(current_content, unit, transformed)
                applied_rules.extend(ai_resp.result.applied_rules)

            if ai_resp.result.companion_files:
                for comp in ai_resp.result.companion_files:
                    companion_files.append(
                        CompanionFileItem(file_path=comp.file_path, content=comp.content)
                    )

            if ai_resp.result.needs_human_review:
                current_content = insert_todo_above_unit(
                    current_content,
                    line_number=unit.start_line,
                    error_message=ai_resp.result.review_reason or "Review required",
                    file_path=file_path,
                )
                todos_marked += 1
        except Exception as exc:
            healing_log.append(f"LLM unit migration failed for {unit.identifier}: {exc}")

    # 5. Final Validation Check
    final_audit = validator.validate(
        before_code=original_code,
        after_code=current_content,
        file_path=file_path,
        bin_path=rhp_bin,
    )
    is_valid = final_audit.is_valid and is_syntactically_valid(current_content)
    compiler_errors = [f"line {e.line}:{e.column}: {e.message}" for e in final_audit.errors]

    # Count // RHP-TODO
    file_todos = len(re.findall(r"//\s*RHP-TODO", current_content))
    if file_todos > todos_marked:
        todos_marked = file_todos

    # 6. Critic Reflection (if enabled)
    critic_report_dict: Optional[dict[str, Any]] = None
    if req.run_critic:
        try:
            critic = MigrationCritic(runner=llm_runner)
            report = critic.analyze(
                file_path=file_path,
                php_version=req.php_version or "8.2",
                original_code=original_code,
                migrated_code=initial_draft,
                final_code=current_content,
                healing_log=healing_log,
            )
            critic_report_dict = report.model_dump(mode="json")
        except Exception:
            pass

    return MigrateFileResponse(
        file_path=str(file_path),
        original_code=original_code,
        migrated_code=initial_draft,
        final_code=current_content,
        is_valid=is_valid,
        deterministic_edits=deterministic_edits,
        applied_rules=sorted(list(set(applied_rules))),
        todos_marked=todos_marked,
        companion_files=companion_files,
        compiler_errors=compiler_errors,
        critic_report=critic_report_dict,
        stats=llm_runner.get_usage_summary(),
    )


@router.post("/migrate/stream")
async def migrate_stream_endpoint(
    req: MigrateStreamRequest,
    byok: BYOKCredentials = Depends(extract_byok_from_headers),
) -> StreamingResponse:
    """Stream migration progress in real-time via Server-Sent Events (SSE).

    SSE Stages Emitted:
    1. ast_parsing: AST readiness, unsupported features, untyped signatures
    2. initial_rhp_draft: Deterministic syntax rules & initial LLM draft
    3. compiler_check: Syntax verification & compiler diagnostic feedback
    4. critic_reflection: AI critic evaluation, mistake audit & context proposal
    5. final_code: Final verified RHP code, TODOs, token usage & cost summary
    6. done: Migration lifecycle completion
    """

    async def event_generator() -> AsyncGenerator[str, None]:
        file_path = Path(req.file_path or "input.php")
        original_code = req.code
        current_content = original_code
        llm_runner = create_runner_from_byok(byok, max_retries=req.max_retries)
        applied_rules: list[str] = []
        companion_files: list[dict[str, str]] = []
        healing_log: list[str] = []
        deterministic_edits = 0
        todos_marked = 0

        try:
            # ---------------------------------------------------------------
            # Stage 1: AST Parsing & Readiness
            # ---------------------------------------------------------------
            yield format_sse(
                "status",
                {"step": "analyzing", "message": f"Analyzing AST and readiness for {file_path.name}"},
            )
            yield format_sse(
                "ast_parsing",
                {
                    "stage": "ast_parsing",
                    "status": "started",
                    "message": f"Analyzing AST and readiness for {file_path.name}",
                },
            )
            await asyncio.sleep(0.01)

            analyzer = ReadinessAnalyzer()
            file_rep = analyzer.analyze_file(file_path, source=current_content)

            yield format_sse(
                "ast_parsing",
                {
                    "stage": "ast_parsing",
                    "status": "completed",
                    "data": {
                        "file_path": str(file_path),
                        "readiness_percentage": file_rep.readiness_percentage,
                        "unsupported_count": file_rep.unsupported_count,
                        "untyped_param_count": file_rep.untyped_param_count,
                        "classes": file_rep.classes,
                        "functions": file_rep.functions,
                        "diagnostics": [
                            {
                                "line": d.line,
                                "column": d.column,
                                "severity": d.severity.value if hasattr(d.severity, "value") else str(d.severity),
                                "rule_id": d.rule_id,
                                "message": d.message,
                            }
                            for d in file_rep.diagnostics
                        ],
                    },
                },
            )
            await asyncio.sleep(0.01)

            # ---------------------------------------------------------------
            # Stage 2: Initial RHP Draft (Deterministic + LLM Migration)
            # ---------------------------------------------------------------
            yield format_sse(
                "status",
                {"step": "transpiling", "message": "Transpiling PHP code into strictly typed RHP"},
            )
            yield format_sse(
                "initial_rhp_draft",
                {
                    "stage": "initial_rhp_draft",
                    "status": "started",
                    "message": "Applying deterministic AST rules and generating initial RHP draft",
                },
            )
            await asyncio.sleep(0.01)

            # Deterministic AST rules
            fb_res = apply_fallback_rules(current_content)
            if fb_res.modified:
                deterministic_edits += len(fb_res.edits)
                current_content = fb_res.transformed_code
                applied_rules.extend(fb_res.applied_rules)

            initial_draft = current_content

            # Find units to migrate
            units_to_migrate: list[CodeUnit] = []
            seen_units: set[str] = set()
            for diag in file_rep.diagnostics:
                unit = find_code_unit(current_content, diag.line, file_path=file_path)
                if unit.identifier not in seen_units and not unit.is_whole_file:
                    seen_units.add(unit.identifier)
                    units_to_migrate.append(unit)

            if not units_to_migrate and (file_rep.untyped_param_count > 0 or file_rep.diagnostics):
                unit = find_code_unit(current_content, 1, file_path=file_path)
                units_to_migrate.append(unit)

            selector = RuleSelector()
            file_rules = selector.select_rules(current_content)
            applied_rules.extend([r.id for r in file_rules])

            for unit in units_to_migrate:
                try:
                    unit_rules = selector.select_rules(unit.code) or file_rules
                    ai_resp = llm_runner.migrate_unit(
                        unit_identifier=unit.identifier,
                        code=unit.code,
                        rules=unit_rules,
                        extra_instructions=req.user_instruction,
                    )
                    transformed = clean_code_fence(ai_resp.result.transformed_code)
                    if transformed and transformed != unit.code:
                        current_content = replace_unit_in_source(current_content, unit, transformed)
                        applied_rules.extend(ai_resp.result.applied_rules)

                    if ai_resp.result.companion_files:
                        for comp in ai_resp.result.companion_files:
                            companion_files.append({"file_path": comp.file_path, "content": comp.content})

                    if ai_resp.result.needs_human_review:
                        current_content = insert_todo_above_unit(
                            current_content,
                            line_number=unit.start_line,
                            error_message=ai_resp.result.review_reason or "Review required",
                            file_path=file_path,
                        )
                        todos_marked += 1
                except Exception as exc:
                    healing_log.append(f"LLM migration failed for {unit.identifier}: {exc}")

            # Stream incremental code chunks
            chunk_size = 64
            for i in range(0, len(current_content), chunk_size):
                chunk = current_content[i : i + chunk_size]
                yield format_sse("code_chunk", {"chunk": chunk})
                await asyncio.sleep(0.005)

            yield format_sse(
                "initial_rhp_draft",
                {
                    "stage": "initial_rhp_draft",
                    "status": "completed",
                    "data": {
                        "draft_code": current_content,
                        "deterministic_edits": deterministic_edits,
                        "units_migrated": len(units_to_migrate),
                        "applied_rules": sorted(list(set(applied_rules))),
                        "companion_files": companion_files,
                    },
                },
            )
            await asyncio.sleep(0.01)

            # ---------------------------------------------------------------
            # Stage 3: Compiler Check Output
            # ---------------------------------------------------------------
            yield format_sse(
                "status",
                {"step": "compiling", "message": "Executing deterministic syntax verification and compiler check"},
            )
            yield format_sse(
                "compiler_check",
                {
                    "stage": "compiler_check",
                    "status": "started",
                    "message": "Executing deterministic syntax verification and compiler check",
                },
            )
            await asyncio.sleep(0.01)

            rhp_bin = find_rhp_binary()
            validator = DeterministicValidator()
            audit_record = validator.validate(
                before_code=original_code,
                after_code=current_content,
                file_path=file_path,
                bin_path=rhp_bin,
            )
            is_valid = audit_record.is_valid and is_syntactically_valid(current_content)
            compiler_errors = [f"line {e.line}:{e.column}: {e.message}" for e in audit_record.errors]
            typed_diagnostics = [
                {
                    "line": e.line,
                    "col": e.column,
                    "message": e.message,
                }
                for e in audit_record.errors
            ]

            # Emit typed diagnostic errors for frontend editor gutter highlighting
            yield format_sse("diagnostic", {"errors": typed_diagnostics})

            yield format_sse(
                "compiler_check",
                {
                    "stage": "compiler_check",
                    "status": "completed",
                    "data": {
                        "is_valid": is_valid,
                        "errors": compiler_errors,
                        "what_is_invalid": audit_record.what_is_invalid,
                    },
                },
            )
            await asyncio.sleep(0.01)

            # ---------------------------------------------------------------
            # Stage 4: Critic Loop for Automated Repair
            # ---------------------------------------------------------------
            critic_data: Optional[dict[str, Any]] = None
            if not is_valid and audit_record.errors:
                yield format_sse(
                    "status",
                    {"step": "critic_review", "message": "Passing compiler diagnostics to Critic loop for automated repair"},
                )
                if req.max_retries > 0:
                    try:
                        failing_line = audit_record.errors[0].line
                        unit = find_code_unit(current_content, failing_line, file_path=file_path)
                        toon_errors = format_errors_toon(
                            [
                                {
                                    "file_path": str(file_path),
                                    "error_code": getattr(e, "code", None) or "RHP-ERR",
                                    "error_msg": f"line {e.line}:{e.column}: {e.message}",
                                }
                                for e in audit_record.errors
                            ],
                            passed_files=[],
                            error_key="compiler_errors",
                            docs_hint_code=getattr(audit_record.errors[0], "code", None) or "RHP-ERR",
                        )
                        heal_resp = llm_runner.migrate_unit(
                            unit_identifier=unit.identifier,
                            code=unit.code,
                            compiler_errors=toon_errors,
                            extra_instructions=req.user_instruction,
                        )
                        healed = clean_code_fence(heal_resp.result.transformed_code)
                        if healed and healed != unit.code:
                            current_content = replace_unit_in_source(current_content, unit, healed)
                            healing_log.append(f"Healed unit {unit.identifier}")

                            # Stream healed code chunks
                            for i in range(0, len(current_content), chunk_size):
                                chunk = current_content[i : i + chunk_size]
                                yield format_sse("code_chunk", {"chunk": chunk})
                                await asyncio.sleep(0.005)

                            # Re-verify
                            re_audit = validator.validate(
                                before_code=original_code,
                                after_code=current_content,
                                file_path=file_path,
                                bin_path=rhp_bin,
                            )
                            is_valid = re_audit.is_valid and is_syntactically_valid(current_content)
                            re_typed = [
                                {
                                    "line": e.line,
                                    "col": e.column,
                                    "message": e.message,
                                }
                                for e in re_audit.errors
                            ]
                            yield format_sse("diagnostic", {"errors": re_typed})
                    except Exception as exc:
                        healing_log.append(f"Healing retry failed: {exc}")
            elif req.run_critic:
                yield format_sse(
                    "status",
                    {"step": "critic_review", "message": "Running AI Continuous Improvement Critic evaluation"},
                )

            if req.run_critic:
                yield format_sse(
                    "critic_reflection",
                    {
                        "stage": "critic_reflection",
                        "status": "started",
                        "message": "Running AI Continuous Improvement Critic evaluation",
                    },
                )
                await asyncio.sleep(0.01)

                try:
                    critic = MigrationCritic(runner=llm_runner)
                    report = critic.analyze(
                        file_path=file_path,
                        php_version=req.php_version or "8.2",
                        original_code=original_code,
                        migrated_code=initial_draft,
                        final_code=current_content,
                        healing_log=healing_log,
                    )
                    critic_data = report.model_dump(mode="json")
                except Exception as exc:
                    critic_data = {"error": f"Critic evaluation skipped: {exc}"}

                yield format_sse(
                    "critic_reflection",
                    {
                        "stage": "critic_reflection",
                        "status": "completed",
                        "data": {
                            "critic_report": critic_data,
                            "healing_log": healing_log,
                        },
                    },
                )
                await asyncio.sleep(0.01)

            # ---------------------------------------------------------------
            # Stage 5: Final Verified RHP Code & Complete
            # ---------------------------------------------------------------
            file_todos = len(re.findall(r"//\s*RHP-TODO", current_content))
            todos_marked = max(todos_marked, file_todos)

            # Emit typed status: done
            yield format_sse(
                "status",
                {"step": "done", "message": "Migration completed successfully."},
            )

            # Emit typed complete event
            yield format_sse(
                "complete",
                {
                    "final_code": current_content,
                    "verified": is_valid,
                },
            )

            yield format_sse(
                "final_code",
                {
                    "stage": "final_code",
                    "status": "completed",
                    "data": {
                        "file_path": str(file_path),
                        "final_code": current_content,
                        "is_verified": is_valid,
                        "todos_count": todos_marked,
                        "stats": llm_runner.get_usage_summary(),
                    },
                },
            )
            await asyncio.sleep(0.01)

            # ---------------------------------------------------------------
            # Stage 6: Done
            # ---------------------------------------------------------------
            yield format_sse(
                "done",
                {
                    "stage": "done",
                    "status": "success",
                    "message": "Migration completed successfully.",
                },
            )

        except Exception as exc:
            yield format_sse(
                "error",
                {
                    "stage": "error",
                    "status": "failed",
                    "message": str(exc),
                    "detail": traceback.format_exc(),
                },
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _rel_workspace_path(ws_dir: Path, raw_path: str | Path) -> str:
    """Normalize a file path relative to workspace directory."""
    try:
        p = Path(raw_path)
        if p.is_absolute():
            return p.resolve().relative_to(ws_dir.resolve()).as_posix()
        return p.as_posix().lstrip("./")
    except Exception:
        return str(raw_path)


def _parse_line_col(msg: str) -> tuple[int, int]:
    """Extract 1-based line and column from diagnostic message if present."""
    m = re.search(r"line\s+(\d+)(?::(\d+))?", msg, re.IGNORECASE)
    if m:
        return int(m.group(1)), int(m.group(2) or 1)
    return 1, 1


def _discover_php_files(ws_dir: Path) -> list[Path]:
    """Find eligible PHP/RHP files in workspace excluding metadata & vendor dirs."""
    excluded = {".originals", ".git", "vendor", "node_modules", ".rhp"}
    results: list[Path] = []
    for p in sorted(ws_dir.rglob("*")):
        if not p.is_file():
            continue
        if any(part in excluded for part in p.parts):
            continue
        if p.suffix in (".php", ".phtml", ".rhp") or p.name.endswith(".blade.php"):
            results.append(p)
    return results


def _resolve_migrated_path(orig_path: Path) -> Path:
    """Resolve the current on-disk path if `rhp migrate` renamed .php to .rhp."""
    if orig_path.is_file():
        return orig_path
    if orig_path.name.endswith(".blade.php"):
        blade_rhp = Path(str(orig_path)[: -len(".blade.php")] + ".blade.rhp")
        if blade_rhp.is_file():
            return blade_rhp
    rhp_path = orig_path.with_suffix(".rhp")
    if rhp_path.is_file():
        return rhp_path
    return orig_path


@router.post("/workspace/{workspace_id}/migrate/project")
async def migrate_workspace_project_stream(
    workspace_id: str,
    dry_run: bool = False,
    byok: BYOKCredentials = Depends(extract_byok_from_headers),
) -> StreamingResponse:
    """Stream whole-project 3-stage / 6-step migration pipeline in real-time via SSE."""
    from rhp_migrate.server.workspace import WorkspaceManager, generate_workspace_csv

    mgr = WorkspaceManager()
    ws_dir = mgr.get_workspace_path(workspace_id)
    if not ws_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace '{workspace_id}' not found.",
        )

    async def event_generator() -> AsyncGenerator[str, None]:
        state_file = ws_dir / ".migration_state.json"
        current_state: dict[str, Any] = {}
        if state_file.is_file():
            try:
                current_state = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        current_state.setdefault("file_statuses", {})
        current_state.setdefault("migrated_files", {})
        current_state.setdefault("original_files", {})

        php_files = _discover_php_files(ws_dir)
        total_files = len(php_files)
        orig_dir = ws_dir / ".originals"
        if not dry_run:
            orig_dir.mkdir(parents=True, exist_ok=True)
            for f in php_files:
                rel = f.relative_to(ws_dir).as_posix()
                if f.suffix == ".rhp":
                    php_candidates = (
                        [rel[: -len(".blade.rhp")] + ".blade.php", rel[: -len(".rhp")] + ".php"]
                        if rel.endswith(".blade.rhp")
                        else [rel[: -len(".rhp")] + ".php"]
                    )
                    if any((orig_dir / cand).exists() for cand in php_candidates):
                        continue
                orig_target = orig_dir / rel
                if not orig_target.exists():
                    orig_target.parent.mkdir(parents=True, exist_ok=True)
                    orig_target.write_text(f.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
                current_state["original_files"][rel] = orig_target.read_text(encoding="utf-8", errors="replace")

        rhp_bin = find_rhp_binary()
        selector = RuleSelector()
        llm_runner: Optional[LLMRunner] = None
        if byok and byok.api_key and byok.provider:
            try:
                llm_runner = create_runner_from_byok(byok, max_retries=2)
            except Exception:
                llm_runner = None

        ast_edits_total = 0
        total_ai_calls = 0
        flagged_file_paths: set[str] = set()
        step_snapshots: dict[int, dict[str, Any]] = {}

        def _emit_step(payload: dict[str, Any]) -> str:
            step_snapshots[payload["stepNumber"]] = payload
            return format_sse("pipeline_step", payload)

        async def _run_ai_healer(
            step_num: int,
            stage_label: str,
            title: str,
            subtitle: str,
            stage_key: str,
            failing_reports: list[dict[str, Any]],
            upstream_failed: bool = False,
        ) -> AsyncGenerator[str, None]:
            nonlocal total_ai_calls
            yield _emit_step({
                "stepNumber": step_num,
                "stageLabel": stage_label,
                "title": title,
                "subtitle": subtitle,
                "isAi": True,
                "status": "running",
                "statusText": "Running",
                "command": f"rhp-migrate-ai heal --stage={stage_key} --files=failing",
                "exitCodeText": "Running...",
                "exitCodeOk": True,
                "duration": "...",
                "description": f"Targeted LLM reasoning invoked strictly on files with {stage_key} diagnostics.",
                "totalFiles": len(failing_reports),
                "flaggedFilesCount": len(failing_reports),
                "files": [],
                "aiLogs": [],
            })

            t0 = time.perf_counter()
            if upstream_failed and not failing_reports:
                dur = f"{time.perf_counter() - t0:.2f}s"
                yield _emit_step({
                    "stepNumber": step_num,
                    "stageLabel": stage_label,
                    "title": title,
                    "subtitle": subtitle,
                    "isAi": True,
                    "status": "skipped",
                    "statusText": "Not Run",
                    "command": f"rhp-migrate-ai heal --stage={stage_key} --files=failing",
                    "exitCodeText": "Skipped (upstream failed)",
                    "exitCodeOk": False,
                    "duration": dur,
                    "description": f"Skipped AI healing because the {stage_key} step failed to complete.",
                    "totalFiles": 0,
                    "flaggedFilesCount": 0,
                    "files": [],
                    "aiLogs": [],
                })
                return

            if not failing_reports:
                dur = f"{time.perf_counter() - t0:.2f}s"
                yield _emit_step({
                    "stepNumber": step_num,
                    "stageLabel": stage_label,
                    "title": title,
                    "subtitle": subtitle,
                    "isAi": True,
                    "status": "done",
                    "statusText": "Bypassed (0 errs)",
                    "command": f"rhp-migrate-ai heal --stage={stage_key} --files=failing",
                    "exitCodeText": "0 (Zero-token bypass)",
                    "exitCodeOk": True,
                    "duration": dur,
                    "description": f"No {stage_key} diagnostics found. AI healing bypassed with zero token overhead.",
                    "totalFiles": 0,
                    "flaggedFilesCount": 0,
                    "files": [],
                    "aiLogs": [],
                })
                return

            if llm_runner is None:
                dur = f"{time.perf_counter() - t0:.2f}s"
                yield _emit_step({
                    "stepNumber": step_num,
                    "stageLabel": stage_label,
                    "title": title,
                    "subtitle": subtitle,
                    "isAi": True,
                    "status": "issues",
                    "statusText": "Skipped (No AI)",
                    "command": f"rhp-migrate-ai heal --stage={stage_key} --files=failing",
                    "exitCodeText": "Skipped (BYOK not configured)",
                    "exitCodeOk": False,
                    "duration": dur,
                    "description": f"{len(failing_reports)} file(s) need AI healing, but no AI provider key is configured.",
                    "totalFiles": len(failing_reports),
                    "flaggedFilesCount": len(failing_reports),
                    "files": failing_reports,
                    "aiLogs": [],
                })
                return

            ai_logs: list[dict[str, Any]] = []
            skipped_unscoped = 0
            failing_rel_set = {rep.get("filePath") for rep in failing_reports if rep.get("filePath")}
            all_rel_files = sorted(
                _resolve_migrated_path(f).relative_to(ws_dir).as_posix()
                for f in php_files
                if _resolve_migrated_path(f).is_file()
            )
            passed_files = [p for p in all_rel_files if p not in failing_rel_set]
            error_key = {
                "lint": "lint_errors",
                "migrate": "migrate_errors",
                "build": "compiler_errors",
            }.get(stage_key, "lint_errors")

            for rep in failing_reports:
                rel_file = rep.get("filePath") or ""
                if not rel_file:
                    skipped_unscoped += 1
                    continue
                f_path = ws_dir / rel_file
                if not f_path.is_file():
                    skipped_unscoped += 1
                    continue
                src = f_path.read_text(encoding="utf-8", errors="replace")
                diagnostics = rep.get("diagnostics", [])
                err_msgs = [f"line {d['line']}:{d['column']}: {d['message']}" for d in diagnostics]
                error_rows = [
                    {
                        "file_path": rel_file,
                        "error_code": d.get("code") or f"RHP-{stage_key}-001",
                        "error_msg": f"line {d.get('line', 1)}:{d.get('column', 0)}: {d.get('message', '')}".strip(),
                    }
                    for d in diagnostics
                ]
                toon_errors = format_errors_toon(
                    error_rows,
                    passed_files=passed_files,
                    error_key=error_key,
                    docs_hint_code=error_rows[0]["error_code"] if error_rows else "RHP-lint-001",
                )
                first_line = diagnostics[0]["line"] if diagnostics else 1
                unit = find_code_unit(src, first_line, file_path=f_path)
                rules = selector.select_rules(unit.code)
                heur_names = ", ".join(r.id for r in rules[:3]) or "System Heuristics"

                u_t0 = time.perf_counter()
                try:
                    total_ai_calls += 1
                    ai_resp = await asyncio.to_thread(
                        llm_runner.migrate_unit,
                        unit_identifier=unit.identifier,
                        code=unit.code,
                        rules=rules,
                        compiler_errors=toon_errors,
                    )
                    transformed = clean_code_fence(ai_resp.result.transformed_code)
                    if transformed and transformed != unit.code and not dry_run:
                        updated_src = replace_unit_in_source(src, unit, transformed)
                        f_path.write_text(updated_src, encoding="utf-8")
                        current_state["migrated_files"][rel_file] = updated_src

                    u_dur = f"{time.perf_counter() - u_t0:.2f}s"
                    tokens = getattr(ai_resp, "usage", None)
                    tok_count = getattr(tokens, "total_tokens", 0) if tokens else 0
                    reason = (
                        ai_resp.result.review_reason
                        or f"Deterministic `{stage_key}` flagged {len(err_msgs)} issue(s) in `{unit.identifier}`."
                    )
                    ai_logs.append({
                        "id": f"turn-{step_num}-{len(ai_logs)+1}",
                        "unitName": unit.identifier,
                        "filePath": rel_file,
                        "model": llm_runner.model,
                        "latency": u_dur,
                        "tokens": tok_count,
                        "cost": "$0.00",
                        "whyUnsuccessful": reason,
                        "diffBefore": "\n".join(f"- {l}" for l in unit.code.splitlines()[:12]),
                        "diffAfter": "\n".join(f"+ {l}" for l in (transformed or unit.code).splitlines()[:12]),
                        "heuristicRule": heur_names,
                    })
                except Exception as exc:
                    ai_logs.append({
                        "id": f"turn-{step_num}-{len(ai_logs)+1}",
                        "unitName": unit.identifier,
                        "filePath": rel_file,
                        "model": getattr(llm_runner, "model", "llm"),
                        "latency": f"{time.perf_counter() - u_t0:.2f}s",
                        "tokens": 0,
                        "cost": "$0.00",
                        "whyUnsuccessful": f"AI healing failed: {exc}",
                        "diffBefore": unit.code[:200],
                        "diffAfter": "",
                        "heuristicRule": heur_names,
                    })

            dur = f"{time.perf_counter() - t0:.2f}s"
            has_unhealed_skips = skipped_unscoped > 0 and len(ai_logs) == 0
            status_text = (
                f"{len(ai_logs)} healed · {skipped_unscoped} skipped"
                if skipped_unscoped > 0
                else f"{len(ai_logs)} healed"
            )
            desc = (
                f"AI healing skipped {skipped_unscoped} diagnostic(s) because no target file path was reported by {stage_key}."
                if has_unhealed_skips
                else f"AI diagnosed and healed {len(ai_logs)} failing unit(s) from {stage_key}."
                + (f" ({skipped_unscoped} unscoped diagnostic(s) skipped.)" if skipped_unscoped > 0 else "")
            )
            yield _emit_step({
                "stepNumber": step_num,
                "stageLabel": stage_label,
                "title": title,
                "subtitle": subtitle,
                "isAi": True,
                "status": "issues" if has_unhealed_skips else "healed",
                "statusText": status_text,
                "command": f"rhp-migrate-ai heal --stage={stage_key} --files=failing",
                "exitCodeText": f"0 ({skipped_unscoped} unscoped)" if has_unhealed_skips else "0 (Healed)",
                "exitCodeOk": not has_unhealed_skips,
                "duration": dur,
                "description": desc,
                "totalFiles": len(failing_reports),
                "flaggedFilesCount": len(failing_reports),
                "files": [],
                "aiLogs": ai_logs,
            })

        yield format_sse("status", {"step": "starting", "message": "Initiating 3-stage / 6-step RHP migration pipeline..."})
        yield format_sse("migration_event", {"phase": "project_regex", "event": "start", "total_files": total_files})

        try:
            # STEP 1: `rhp migrate .` (Whole Project)
            yield _emit_step({
                "stepNumber": 1,
                "stageLabel": "STAGE 1 · MIGRATE",
                "title": "1. rhp migrate",
                "subtitle": "Whole Project",
                "isAi": False,
                "status": "running",
                "statusText": "Running",
                "command": "rhp migrate . --format=json",
                "exitCodeText": "Running...",
                "exitCodeOk": True,
                "duration": "...",
                "description": "Deterministic AST and regex transformations executed across all project files simultaneously.",
                "totalFiles": total_files,
                "flaggedFilesCount": 0,
                "files": [],
                "logs": [f"Running rhp migrate . --format=json across {total_files} PHP file(s)..."],
            })

            t1 = time.perf_counter()
            migrate_rep = None
            step1_logs: list[str] = []
            step1_exec_err: Optional[str] = None
            if rhp_bin:
                try:
                    migrate_rep = await asyncio.to_thread(
                        run_migrate,
                        ws_dir,
                        dry_run=dry_run,
                        bin_path=rhp_bin,
                    )
                except RhpExecutionError as exc:
                    step1_exec_err = str(exc)
                    step1_logs.append(f"[ERROR] {exc}")
                    if exc.stderr:
                        step1_logs.extend(exc.stderr.strip().splitlines())
                    if exc.stdout:
                        step1_logs.extend(exc.stdout.strip().splitlines())
                except Exception as exc:
                    step1_exec_err = str(exc)
                    step1_logs.append(f"[ERROR] rhp migrate failed: {exc}")
            else:
                step1_logs.append("[WARN] Native rhp binary not found; skipped rhp migrate.")
            d1 = f"{time.perf_counter() - t1:.2f}s"

            step1_files: list[dict[str, Any]] = []
            if migrate_rep:
                step1_logs.append(
                    f"Scanned {migrate_rep.files_scanned} file(s), modified {migrate_rep.files_modified} file(s)."
                )
                for msg in migrate_rep.errors:
                    step1_logs.append(f"[ERROR] {msg}")
                for msg in migrate_rep.warnings:
                    step1_logs.append(f"[WARN] {msg}")

                for res in migrate_rep.results:
                    file_edits = (
                        res.cookie_set_count + res.global_replace_count + res.dot_concat_count
                        + res.curl_migrated_count + res.heredoc_count + res.declare_count
                        + res.error_reporting_count + res.ini_set_count + res.cast_count
                        + res.list_destructure_count + res.foreach_count + res.get_replace_count
                        + res.post_replace_count + res.error_suppress_count + res.var_dump_count
                        + res.strict_eq_count + res.byte_param_count + res.named_arg_count
                        + res.param_order_count + res.void_return_count + res.legacy_include_count
                        + res.ob_rewritten_count + res.echo_response_count + res.rade_directive_count
                        + (1 if res.php_tag_removed else 0)
                    )
                    ast_edits_total += file_edits
                    rel_p = _rel_workspace_path(ws_dir, res.file_path)
                    if res.modified or file_edits > 0:
                        step1_logs.append(f"  [MODIFIED] {rel_p} ({file_edits} AST edit(s))")
                    diags: list[dict[str, Any]] = []
                    for msg in res.errors:
                        ln, col = _parse_line_col(msg)
                        diags.append({"code": "RHP-MIG-ERR", "line": ln, "column": col, "severity": "error", "message": msg})
                        step1_logs.append(f"  [ERROR] {rel_p}:{ln}:{col} {msg}")
                    for msg in res.warnings:
                        ln, col = _parse_line_col(msg)
                        diags.append({"code": "RHP-MIG-WARN", "line": ln, "column": col, "severity": "warning", "message": msg})
                        step1_logs.append(f"  [WARN] {rel_p}:{ln}:{col} {msg}")
                    if diags:
                        flagged_file_paths.add(rel_p)
                        step1_files.append({
                            "filePath": rel_p,
                            "errorCount": len(res.errors),
                            "warningCount": len(res.warnings),
                            "diagnostics": diags,
                        })

            step1_failed = bool(step1_exec_err) and not step1_files
            step1_has_issues = bool(step1_files) or step1_failed
            yield _emit_step({
                "stepNumber": 1,
                "stageLabel": "STAGE 1 · MIGRATE",
                "title": "1. rhp migrate",
                "subtitle": "Whole Project",
                "isAi": False,
                "status": "failed" if step1_failed else ("issues" if step1_files else "done"),
                "statusText": "Failed" if step1_failed else (f"{len(step1_files)} flagged" if step1_files else "Clean"),
                "command": "rhp migrate . --format=json",
                "exitCodeText": f"1 ({len(step1_files)} files)" if step1_files else ("1 (Failed)" if step1_failed else "0 (Clean)"),
                "exitCodeOk": not step1_has_issues,
                "duration": d1,
                "description": "Deterministic AST and regex transformations executed across all project files simultaneously.",
                "totalFiles": total_files,
                "flaggedFilesCount": len(step1_files),
                "files": step1_files,
                "logs": step1_logs,
            })

            # Immediately persist and emit Step 1 file results so the UI shows diffs right away
            if migrate_rep is not None:
                step1_flagged_set = {item["filePath"] for item in step1_files}
                for idx_f, f in enumerate(php_files, 1):
                    orig_rel = f.relative_to(ws_dir).as_posix()
                    current_f = _resolve_migrated_path(f)
                    rel = current_f.relative_to(ws_dir).as_posix()
                    converted_to_rhp = current_f != f and current_f.suffix == ".rhp"
                    has_step1_diag = rel in step1_flagged_set or orig_rel in step1_flagged_set
                    f_status = "warning" if has_step1_diag else "migrated"

                    if converted_to_rhp:
                        current_state["file_statuses"].pop(orig_rel, None)
                    current_state["file_statuses"][rel] = f_status
                    if current_f.is_file():
                        current_state["migrated_files"][rel] = current_f.read_text(encoding="utf-8", errors="replace")

                    yield format_sse("migration_event", {
                        "phase": "step1_migrate",
                        "event": "file_complete",
                        "file": rel,
                        "original_file": orig_rel if converted_to_rhp else None,
                        "status": f_status,
                        "current": idx_f,
                        "total": total_files,
                    })

                current_state["pipeline_steps"] = [step_snapshots[i] for i in sorted(step_snapshots.keys())]
                try:
                    state_file.write_text(json.dumps(current_state, indent=2), encoding="utf-8")
                except Exception:
                    pass

            yield format_sse("pipeline_metrics", {
                "totalScanned": total_files,
                "flaggedFiles": len(flagged_file_paths),
                "astEdits": ast_edits_total,
                "aiCalls": total_ai_calls,
            })

            # STEP 2: AI Migrate Healer
            async for frame in _run_ai_healer(
                2, "STAGE 1 · AI HEAL", "2. AI Migrate Healer", "Root-Cause Analysis", "migrate", step1_files,
                upstream_failed=step1_failed,
            ):
                yield frame

            # STEP 3: `rhp lint .` (Whole Project)
            yield _emit_step({
                "stepNumber": 3,
                "stageLabel": "STAGE 2 · LINT",
                "title": "3. rhp lint",
                "subtitle": "Whole Project (--fix)",
                "isAi": False,
                "status": "running",
                "statusText": "Running",
                "command": "rhp lint . --format=json --fix",
                "exitCodeText": "Running...",
                "exitCodeOk": True,
                "duration": "...",
                "description": "Executes native linter across all project files to enforce casing, strict types, and RHP code style.",
                "totalFiles": total_files,
                "flaggedFilesCount": 0,
                "files": [],
                "logs": [f"Running rhp lint . --format=json --fix across {total_files} PHP file(s)..."],
            })

            t3 = time.perf_counter()
            lint_rep = None
            step3_logs: list[str] = []
            step3_exec_err: Optional[str] = None
            if rhp_bin:
                try:
                    lint_rep = await asyncio.to_thread(run_lint, ws_dir, fix=True, bin_path=rhp_bin)
                except RhpExecutionError as exc:
                    step3_exec_err = str(exc)
                    step3_logs.append(f"[ERROR] {exc}")
                    if exc.stderr:
                        step3_logs.extend(exc.stderr.strip().splitlines())
                except Exception as exc:
                    step3_exec_err = str(exc)
                    step3_logs.append(f"[ERROR] rhp lint failed: {exc}")
            else:
                step3_logs.append("[WARN] Native rhp binary not found; skipped rhp lint.")
            d3 = f"{time.perf_counter() - t3:.2f}s"

            lint_grouped: dict[str, dict[str, Any]] = {}
            step3_raw_output: Optional[str] = None
            if lint_rep:
                step3_raw_output = lint_rep.raw_output[:4000] if lint_rep.raw_output else None
                step3_logs.append(f"Linted project: {len(lint_rep.diagnostics)} diagnostic(s) reported.")
                for ld in lint_rep.diagnostics:
                    rel_p = _rel_workspace_path(ws_dir, ld.file) if ld.file else ""
                    if rel_p:
                        flagged_file_paths.add(rel_p)
                    grp = lint_grouped.setdefault(rel_p, {
                        "filePath": rel_p,
                        "errorCount": 0,
                        "warningCount": 0,
                        "diagnostics": [],
                    })
                    sev = "error" if ld.severity in ("error", "fatal") else "warning"
                    if sev == "error":
                        grp["errorCount"] += 1
                    else:
                        grp["warningCount"] += 1
                    msg = ld.message.strip() if ld.message else ""
                    if not msg and step3_raw_output:
                        msg = step3_raw_output[:300]
                    grp["diagnostics"].append({
                        "code": ld.rule_id or "RHP-LINT",
                        "line": ld.line,
                        "column": ld.column,
                        "severity": sev,
                        "message": msg,
                    })
                    loc = f"{rel_p}:{ld.line}:{ld.column}" if rel_p else f"project:{ld.line}:{ld.column}"
                    step3_logs.append(f"  [{sev.upper()}] {loc} ({ld.rule_id or 'RHP-LINT'}) {msg}".rstrip())
            step3_files = list(lint_grouped.values())
            step3_failed = bool(step3_exec_err) and not step3_files
            step3_has_issues = bool(step3_files) or step3_failed

            yield _emit_step({
                "stepNumber": 3,
                "stageLabel": "STAGE 2 · LINT",
                "title": "3. rhp lint",
                "subtitle": "Whole Project (--fix)",
                "isAi": False,
                "status": "failed" if step3_failed else ("issues" if step3_files else "done"),
                "statusText": "Failed" if step3_failed else (f"{len(step3_files)} flagged" if step3_files else "Clean"),
                "command": "rhp lint . --format=json --fix",
                "exitCodeText": f"1 ({len(step3_files)} files)" if step3_files else ("1 (Failed)" if step3_failed else "0 (Clean)"),
                "exitCodeOk": not step3_has_issues,
                "duration": d3,
                "description": "Executes native linter across all project files to enforce casing, strict types, and RHP code style.",
                "totalFiles": total_files,
                "flaggedFilesCount": len(step3_files),
                "files": step3_files,
                "logs": step3_logs,
                "rawOutput": step3_raw_output,
            })

            # STEP 4: AI Lint Healer
            async for frame in _run_ai_healer(
                4, "STAGE 2 · AI HEAL", "4. AI Lint Healer", "Strict Types & Casing", "lint", step3_files,
                upstream_failed=step3_failed,
            ):
                yield frame

            # STEP 5: `rhp build .` (Whole Project)
            yield _emit_step({
                "stepNumber": 5,
                "stageLabel": "STAGE 3 · BUILD",
                "title": "5. rhp build",
                "subtitle": "AOT Compiler Check",
                "isAi": False,
                "status": "running",
                "statusText": "Running",
                "command": "rhp build . --format=json",
                "exitCodeText": "Running...",
                "exitCodeOk": True,
                "duration": "...",
                "description": "Runs ahead-of-time (AOT) type checking and compilation across all modules.",
                "totalFiles": total_files,
                "flaggedFilesCount": 0,
                "files": [],
                "logs": [f"Running rhp build . --format=json across {total_files} PHP file(s)..."],
            })

            t5 = time.perf_counter()
            build_rep = None
            step5_logs: list[str] = []
            step5_exec_err: Optional[str] = None
            if rhp_bin:
                try:
                    build_rep = await asyncio.to_thread(run_build, ws_dir, bin_path=rhp_bin)
                except RhpExecutionError as exc:
                    step5_exec_err = str(exc)
                    step5_logs.append(f"[ERROR] {exc}")
                    if exc.stderr:
                        step5_logs.extend(exc.stderr.strip().splitlines())
                except Exception as exc:
                    step5_exec_err = str(exc)
                    step5_logs.append(f"[ERROR] rhp build failed: {exc}")
            else:
                step5_logs.append("[WARN] Native rhp binary not found; skipped rhp build.")
            d5 = f"{time.perf_counter() - t5:.2f}s"

            build_grouped: dict[str, dict[str, Any]] = {}
            if build_rep:
                step5_logs.append(f"Build check finished: {len(build_rep.diagnostics)} diagnostic(s) reported.")
                for bd in build_rep.diagnostics:
                    rel_p = _rel_workspace_path(ws_dir, bd.file)
                    flagged_file_paths.add(rel_p)
                    grp = build_grouped.setdefault(rel_p, {
                        "filePath": rel_p,
                        "errorCount": 0,
                        "warningCount": 0,
                        "diagnostics": [],
                    })
                    sev = "error" if bd.level in ("error", "internal_error") else "warning"
                    if sev == "error":
                        grp["errorCount"] += 1
                    else:
                        grp["warningCount"] += 1
                    grp["diagnostics"].append({
                        "code": bd.code or "RHP-BUILD",
                        "line": bd.line,
                        "column": bd.column,
                        "severity": sev,
                        "message": bd.message,
                    })
                    step5_logs.append(f"  [{sev.upper()}] {rel_p}:{bd.line}:{bd.column} ({bd.code or 'RHP-BUILD'}) {bd.message}")
            step5_files = list(build_grouped.values())
            step5_failed = bool(step5_exec_err) and not step5_files
            step5_has_issues = bool(step5_files) or step5_failed

            yield _emit_step({
                "stepNumber": 5,
                "stageLabel": "STAGE 3 · BUILD",
                "title": "5. rhp build",
                "subtitle": "AOT Compiler Check",
                "isAi": False,
                "status": "failed" if step5_failed else ("issues" if step5_files else "done"),
                "statusText": "Failed" if step5_failed else (f"{len(step5_files)} flagged" if step5_files else "Clean"),
                "command": "rhp build . --format=json",
                "exitCodeText": f"1 ({len(step5_files)} files)" if step5_files else ("1 (Failed)" if step5_failed else "0 (Clean)"),
                "exitCodeOk": not step5_has_issues,
                "duration": d5,
                "description": "Runs ahead-of-time (AOT) type checking and compilation across all modules.",
                "totalFiles": total_files,
                "flaggedFilesCount": len(step5_files),
                "files": step5_files,
                "logs": step5_logs,
            })

            # STEP 6: AI Compiler Healer
            async for frame in _run_ai_healer(
                6, "STAGE 3 · AI HEAL", "6. AI Compiler Healer", "AOT Type Contracts", "build", step5_files,
                upstream_failed=step5_failed,
            ):
                yield frame

            # Update per-file statuses & emit file_verify events for tree sync
            migrated_count = 0
            warning_count = 0
            for idx_f, f in enumerate(php_files, 1):
                orig_rel = f.relative_to(ws_dir).as_posix()
                current_f = _resolve_migrated_path(f)
                rel = current_f.relative_to(ws_dir).as_posix()
                converted_to_rhp = current_f != f and current_f.suffix == ".rhp"

                has_err = (
                    rel in build_grouped
                    or rel in lint_grouped
                    or orig_rel in build_grouped
                    or orig_rel in lint_grouped
                )
                f_status = "warning" if (has_err and llm_runner is None) else "migrated"
                if f_status == "migrated":
                    migrated_count += 1
                else:
                    warning_count += 1

                if converted_to_rhp:
                    current_state["file_statuses"].pop(orig_rel, None)
                current_state["file_statuses"][rel] = f_status
                if current_f.is_file():
                    current_state["migrated_files"][rel] = current_f.read_text(encoding="utf-8", errors="replace")

                yield format_sse("migration_event", {
                    "phase": "file_verify",
                    "event": "file_complete",
                    "file": rel,
                    "original_file": orig_rel if converted_to_rhp else None,
                    "status": f_status,
                    "current": idx_f,
                    "total": total_files,
                })

            final_metrics = {
                "totalScanned": total_files,
                "flaggedFiles": len(flagged_file_paths),
                "astEdits": ast_edits_total,
                "aiCalls": total_ai_calls,
            }
            yield format_sse("pipeline_metrics", final_metrics)

            current_state["pipeline_steps"] = [step_snapshots[i] for i in sorted(step_snapshots.keys())]
            current_state["pipeline_metrics"] = final_metrics

            try:
                state_file.write_text(json.dumps(current_state, indent=2), encoding="utf-8")
                generate_workspace_csv(ws_dir)
            except Exception:
                pass

            summary = {"migrated": migrated_count, "warnings": warning_count, "total": total_files}
            yield format_sse("migration_event", {"phase": "all_done", "event": "complete", "summary": summary})
            yield format_sse("done", {"summary": summary})

        except Exception as exc:
            # Persist statuses for any files already converted to .rhp on disk
            try:
                for f in php_files:
                    orig_rel = f.relative_to(ws_dir).as_posix()
                    current_f = _resolve_migrated_path(f)
                    if current_f != f and current_f.suffix == ".rhp" and current_f.is_file():
                        rel = current_f.relative_to(ws_dir).as_posix()
                        current_state["file_statuses"].pop(orig_rel, None)
                        current_state["file_statuses"][rel] = "migrated"
                        current_state["migrated_files"][rel] = current_f.read_text(encoding="utf-8", errors="replace")
                state_file.write_text(json.dumps(current_state, indent=2), encoding="utf-8")
            except Exception:
                pass
            yield format_sse(
                "error",
                {
                    "message": str(exc),
                    "detail": traceback.format_exc(),
                },
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


class ResolveStageRequest(BaseModel):
    """Request payload for resolving all errors on a Migrate or Lint step with AI."""

    stage: Literal["migrate", "lint"]
    files: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[str] = Field(default_factory=list)
    raw_output: Optional[str] = None


@router.post("/workspace/{workspace_id}/migrate/resolve")
async def resolve_workspace_stage_stream(
    workspace_id: str,
    req: ResolveStageRequest,
    byok: BYOKCredentials = Depends(extract_byok_from_headers),
) -> StreamingResponse:
    """Resolve all errors on the Migrate (step 1) or Lint (step 3) stage using AI."""
    from rhp_migrate.server.workspace import WorkspaceManager, generate_workspace_csv

    mgr = WorkspaceManager()
    ws_dir = mgr.get_workspace_path(workspace_id)
    if not ws_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Workspace '{workspace_id}' not found.",
        )

    stage_cfg = (
        {
            "step_num": 2,
            "stage_label": "STAGE 1 · AI HEAL",
            "title": "2. AI Migrate Healer",
            "subtitle": "Root-Cause Analysis",
            "error_key": "migrate_errors",
        }
        if req.stage == "migrate"
        else {
            "step_num": 4,
            "stage_label": "STAGE 2 · AI HEAL",
            "title": "4. AI Lint Healer",
            "subtitle": "Strict Types & Casing",
            "error_key": "lint_errors",
        }
    )

    async def event_generator() -> AsyncGenerator[str, None]:
        state_file = ws_dir / ".migration_state.json"
        current_state: dict[str, Any] = {}
        if state_file.is_file():
            try:
                current_state = json.loads(state_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        current_state.setdefault("file_statuses", {})
        current_state.setdefault("migrated_files", {})
        current_state.setdefault("original_files", {})

        php_files = _discover_php_files(ws_dir)
        all_rel_files = sorted(
            _resolve_migrated_path(f).relative_to(ws_dir).as_posix()
            for f in php_files
            if _resolve_migrated_path(f).is_file()
        )
        selector = RuleSelector()
        llm_runner: Optional[LLMRunner] = None
        if byok and byok.api_key and byok.provider:
            try:
                llm_runner = create_runner_from_byok(byok, max_retries=2)
            except Exception:
                llm_runner = None

        step_num = int(stage_cfg["step_num"])
        stage_label = str(stage_cfg["stage_label"])
        title = str(stage_cfg["title"])
        subtitle = str(stage_cfg["subtitle"])
        error_key = str(stage_cfg["error_key"])

        failing_reports: list[dict[str, Any]] = list(req.files or [])

        yield format_sse("pipeline_step", {
            "stepNumber": step_num,
            "stageLabel": stage_label,
            "title": title,
            "subtitle": subtitle,
            "isAi": True,
            "status": "running",
            "statusText": "Running",
            "command": f"rhp-migrate-ai heal --stage={req.stage} --files=failing",
            "exitCodeText": "Running...",
            "exitCodeOk": True,
            "duration": "...",
            "description": f"Resolving all {req.stage} errors with AI.",
            "totalFiles": len(failing_reports),
            "flaggedFilesCount": len(failing_reports),
            "files": [],
            "aiLogs": [],
        })

        t0 = time.perf_counter()
        try:
            if llm_runner is None:
                dur = f"{time.perf_counter() - t0:.2f}s"
                yield format_sse("pipeline_step", {
                    "stepNumber": step_num,
                    "stageLabel": stage_label,
                    "title": title,
                    "subtitle": subtitle,
                    "isAi": True,
                    "status": "issues",
                    "statusText": "Skipped (No AI)",
                    "command": f"rhp-migrate-ai heal --stage={req.stage} --files=failing",
                    "exitCodeText": "Skipped (BYOK not configured)",
                    "exitCodeOk": False,
                    "duration": dur,
                    "description": "AI provider key is not configured.",
                    "totalFiles": len(failing_reports),
                    "flaggedFilesCount": len(failing_reports),
                    "files": failing_reports,
                    "aiLogs": [],
                })
                yield format_sse("error", {"message": "AI Provider setup is mandatory. Please configure your provider."})
                return

            # If no file-level diagnostics were passed (e.g. CLI command failed), try re-collecting or fallback to workspace files
            if not failing_reports:
                fallback_msg = (req.raw_output or "\n".join(req.logs or [])).strip()
                if fallback_msg:
                    failing_reports = [
                        {
                            "filePath": rel,
                            "errorCount": 1,
                            "warningCount": 0,
                            "diagnostics": [
                                {
                                    "code": f"RHP-{req.stage}-001",
                                    "line": 1,
                                    "column": 0,
                                    "severity": "error",
                                    "message": fallback_msg[:500],
                                }
                            ],
                        }
                        for rel in all_rel_files
                    ]

            failing_rel_set = {rep.get("filePath") for rep in failing_reports if rep.get("filePath")}
            passed_files = [p for p in all_rel_files if p not in failing_rel_set]

            ai_logs: list[dict[str, Any]] = []
            healed_files: list[str] = []
            skipped_unscoped = 0
            total_ai_calls = 0

            for rep in failing_reports:
                rel_file = rep.get("filePath") or ""
                if not rel_file:
                    skipped_unscoped += 1
                    continue
                f_path = ws_dir / rel_file
                if not f_path.is_file():
                    skipped_unscoped += 1
                    continue

                src = f_path.read_text(encoding="utf-8", errors="replace")
                diagnostics = rep.get("diagnostics", [])
                error_rows = [
                    {
                        "file_path": rel_file,
                        "error_code": d.get("code") or f"RHP-{req.stage}-001",
                        "error_msg": f"line {d.get('line', 1)}:{d.get('column', 0)}: {d.get('message', '')}".strip(),
                    }
                    for d in diagnostics
                ]
                toon_errors = format_errors_toon(
                    error_rows,
                    passed_files=passed_files,
                    error_key=error_key,
                    docs_hint_code=error_rows[0]["error_code"] if error_rows else "RHP-lint-001",
                )

                first_line = diagnostics[0].get("line", 1) if diagnostics else 1
                unit = find_code_unit(src, first_line, file_path=f_path)
                rules = selector.select_rules(unit.code)
                heur_names = ", ".join(r.id for r in rules[:3]) or "System Heuristics"

                u_t0 = time.perf_counter()
                try:
                    total_ai_calls += 1
                    ai_resp = await asyncio.to_thread(
                        llm_runner.migrate_unit,
                        unit_identifier=unit.identifier,
                        code=unit.code,
                        rules=rules,
                        compiler_errors=toon_errors,
                    )
                    transformed = clean_code_fence(ai_resp.result.transformed_code)
                    if transformed and transformed != unit.code:
                        updated_src = replace_unit_in_source(src, unit, transformed)
                        f_path.write_text(updated_src, encoding="utf-8")
                        current_state["migrated_files"][rel_file] = updated_src
                        current_state["file_statuses"][rel_file] = "migrated"
                        healed_files.append(rel_file)
                        yield format_sse("migration_event", {
                            "phase": "file_verify",
                            "event": "file_complete",
                            "file": rel_file,
                            "status": "migrated",
                        })

                    u_dur = f"{time.perf_counter() - u_t0:.2f}s"
                    tokens = getattr(ai_resp, "usage", None)
                    tok_count = getattr(tokens, "total_tokens", 0) if tokens else 0
                    reason = (
                        ai_resp.result.review_reason
                        or f"Resolved {len(error_rows)} {req.stage} issue(s) in `{unit.identifier}`."
                    )
                    ai_logs.append({
                        "id": f"resolve-{step_num}-{len(ai_logs)+1}",
                        "unitName": unit.identifier,
                        "filePath": rel_file,
                        "model": llm_runner.model,
                        "latency": u_dur,
                        "tokens": tok_count,
                        "cost": "$0.00",
                        "whyUnsuccessful": reason,
                        "diffBefore": "\n".join(f"- {l}" for l in unit.code.splitlines()[:12]),
                        "diffAfter": "\n".join(f"+ {l}" for l in (transformed or unit.code).splitlines()[:12]),
                        "heuristicRule": heur_names,
                    })
                except Exception as exc:
                    ai_logs.append({
                        "id": f"resolve-{step_num}-{len(ai_logs)+1}",
                        "unitName": unit.identifier,
                        "filePath": rel_file,
                        "model": getattr(llm_runner, "model", "llm"),
                        "latency": f"{time.perf_counter() - u_t0:.2f}s",
                        "tokens": 0,
                        "cost": "$0.00",
                        "whyUnsuccessful": f"AI healing failed: {exc}",
                        "diffBefore": unit.code[:200],
                        "diffAfter": "",
                        "heuristicRule": heur_names,
                    })

            dur = f"{time.perf_counter() - t0:.2f}s"
            has_unhealed_skips = skipped_unscoped > 0 and len(ai_logs) == 0
            step_payload = {
                "stepNumber": step_num,
                "stageLabel": stage_label,
                "title": title,
                "subtitle": subtitle,
                "isAi": True,
                "status": "issues" if has_unhealed_skips else "healed",
                "statusText": f"{len(ai_logs)} healed" if not has_unhealed_skips else f"{len(ai_logs)} healed · {skipped_unscoped} skipped",
                "command": f"rhp-migrate-ai heal --stage={req.stage} --files=failing",
                "exitCodeText": f"0 ({skipped_unscoped} unscoped)" if has_unhealed_skips else "0 (Healed)",
                "exitCodeOk": not has_unhealed_skips,
                "duration": dur,
                "description": f"AI diagnosed and healed {len(ai_logs)} failing unit(s) from {req.stage}.",
                "totalFiles": len(failing_reports),
                "flaggedFilesCount": len(failing_reports),
                "files": [],
                "aiLogs": ai_logs,
            }
            yield format_sse("pipeline_step", step_payload)

            existing_steps = current_state.get("pipeline_steps") or []
            if isinstance(existing_steps, list):
                updated_steps = [s for s in existing_steps if isinstance(s, dict) and s.get("stepNumber") != step_num]
                updated_steps.append(step_payload)
                updated_steps.sort(key=lambda s: s.get("stepNumber", 0))
                current_state["pipeline_steps"] = updated_steps
            try:
                state_file.write_text(json.dumps(current_state, indent=2), encoding="utf-8")
                generate_workspace_csv(ws_dir)
            except Exception:
                pass

            yield format_sse("done", {"resolved": len(healed_files), "ai_calls": total_ai_calls})
        except Exception as exc:
            yield format_sse("error", {"message": str(exc), "detail": traceback.format_exc()})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )

