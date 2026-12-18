"""WebSocket endpoint for live streaming of `rhp migrate` and `rhp lint` CLI output."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from rhp_migrate.engine.rhp_cli import (
    RhpNotFoundError,
    find_rhp_binary,
    stream_lint,
    stream_migrate,
)
from rhp_migrate.server.workspace import WorkspaceManager

logger = logging.getLogger("rhp_migrate.server.ws")

router = APIRouter()


def _resolve_target_in_workspace(ws_dir: Path, rel_path: Optional[str]) -> Path:
    """Resolve an optional relative path inside `ws_dir`, rejecting path traversal."""
    if not rel_path:
        return ws_dir
    ws_root = ws_dir.resolve()
    candidate = (ws_root / rel_path).resolve()
    candidate.relative_to(ws_root)
    return candidate


async def _run_cli_stream_task(
    websocket: WebSocket,
    *,
    action: str,
    ws_dir: Path,
    payload: dict[str, Any],
    cancel_event: asyncio.Event,
) -> None:
    """Execute `stream_lint` or `stream_migrate` and forward events over WebSocket."""
    try:
        rhp_bin = find_rhp_binary()
    except RhpNotFoundError as exc:
        await websocket.send_json({"type": "error", "action": action, "message": str(exc)})
        return

    try:
        target = _resolve_target_in_workspace(ws_dir, payload.get("path"))
    except ValueError:
        await websocket.send_json({
            "type": "error",
            "action": action,
            "message": "Invalid target path: must stay within workspace.",
        })
        return

    if action == "lint":
        fix = bool(payload.get("fix", False))
        await websocket.send_json({
            "type": "started",
            "action": "lint",
            "fix": fix,
            "path": str(payload.get("path") or "."),
        })
        stream_iter = stream_lint(
            target,
            bin_path=rhp_bin,
            fix=fix,
            cancel_event=cancel_event,
        )
    elif action == "migrate":
        dry_run = bool(payload.get("dry_run", False))
        php_version = int(payload.get("php_version", 7))
        file_path_raw = payload.get("file_path")
        file_path = None
        if file_path_raw:
            try:
                file_path = _resolve_target_in_workspace(ws_dir, str(file_path_raw))
            except ValueError:
                await websocket.send_json({
                    "type": "error",
                    "action": "migrate",
                    "message": "Invalid file_path: must stay within workspace.",
                })
                return
        await websocket.send_json({
            "type": "started",
            "action": "migrate",
            "dry_run": dry_run,
            "php_version": php_version,
            "path": str(payload.get("path") or "."),
        })
        stream_iter = stream_migrate(
            target,
            dry_run=dry_run,
            php_version=php_version,
            bin_path=rhp_bin,
            file_path=file_path,
            project_root=ws_dir,
            cancel_event=cancel_event,
        )
    else:
        await websocket.send_json({
            "type": "error",
            "message": f"Unsupported action '{action}'. Expected 'lint', 'migrate', 'cancel', or 'ping'.",
        })
        return

    try:
        async for event in stream_iter:
            await websocket.send_json({"action": action, **event})
    except WebSocketDisconnect:
        cancel_event.set()
        raise
    except Exception as exc:
        logger.exception("WebSocket CLI stream failed for action=%s", action)
        with contextlib.suppress(Exception):
            await websocket.send_json({
                "type": "error",
                "action": action,
                "message": str(exc),
            })


@router.websocket("/ws/workspace/{workspace_id}/cli")
async def workspace_cli_websocket(websocket: WebSocket, workspace_id: str) -> None:
    """Interactive WebSocket endpoint streaming `rhp lint` and `rhp migrate` NDJSON events."""
    await websocket.accept()

    mgr = WorkspaceManager()
    ws_dir = mgr.get_workspace_path(workspace_id)
    if not ws_dir.exists():
        await websocket.send_json({
            "type": "error",
            "message": f"Workspace '{workspace_id}' not found.",
        })
        await websocket.close(code=4404)
        return

    await websocket.send_json({
        "type": "ready",
        "workspace_id": workspace_id,
    })

    active_task: Optional[asyncio.Task[None]] = None
    cancel_event: Optional[asyncio.Event] = None

    try:
        while True:
            raw_msg = await websocket.receive_text()
            try:
                payload = json.loads(raw_msg)
            except json.JSONDecodeError:
                await websocket.send_json({
                    "type": "error",
                    "message": "Invalid JSON message.",
                })
                continue

            if not isinstance(payload, dict):
                await websocket.send_json({
                    "type": "error",
                    "message": "Expected a JSON object.",
                })
                continue

            action = str(payload.get("action", "")).strip().lower()

            if action == "ping":
                await websocket.send_json({"type": "pong"})
                continue

            if action == "cancel":
                if active_task is not None and not active_task.done() and cancel_event is not None:
                    cancel_event.set()
                else:
                    await websocket.send_json({"type": "cancelled", "idle": True})
                continue

            if action not in ("lint", "migrate"):
                await websocket.send_json({
                    "type": "error",
                    "message": f"Unsupported action '{action}'. Expected 'lint', 'migrate', 'cancel', or 'ping'.",
                })
                continue

            if active_task is not None and not active_task.done():
                await websocket.send_json({
                    "type": "error",
                    "action": action,
                    "message": "A CLI command is already running. Send 'cancel' first.",
                })
                continue

            cancel_event = asyncio.Event()
            active_task = asyncio.create_task(
                _run_cli_stream_task(
                    websocket,
                    action=action,
                    ws_dir=ws_dir,
                    payload=payload,
                    cancel_event=cancel_event,
                )
            )
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected for workspace=%s", workspace_id)
    finally:
        if cancel_event is not None:
            cancel_event.set()
        if active_task is not None and not active_task.done():
            active_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await active_task
