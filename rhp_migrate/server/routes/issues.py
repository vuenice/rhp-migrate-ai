"""Issue reporting routes for capturing unclear CLI outputs and diagnostics."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Optional
import urllib.error
import urllib.parse
import urllib.request
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from rhp_migrate.server.config import find_workspace_root

logger = logging.getLogger(__name__)
router = APIRouter()

DEFAULT_GITHUB_REPO = "vuenice/rhp-migrate-ai"


def get_issues_dir() -> Path:
    """Resolve the directory where issue reports (.md and .json) are persisted."""
    env_dir = os.environ.get("RHP_ISSUES_DIR")
    if env_dir:
        return Path(env_dir).resolve()
    return find_workspace_root() / ".rhp" / "issues"


class IssueReportRequest(BaseModel):
    """Structured issue report payload submitted from the UI."""

    title: str = Field(..., min_length=1, max_length=300)
    user_note: str = Field("", max_length=5000)
    workspace_id: Optional[str] = None
    step_number: Optional[int] = None
    step_title: Optional[str] = None
    command: Optional[str] = None
    exit_code_text: Optional[str] = None
    file_path: Optional[str] = None
    diagnostic: Optional[dict[str, Any]] = None
    logs: list[str] = Field(default_factory=list)
    raw_output: Optional[str] = None


class IssueReportResponse(BaseModel):
    """Response returned after saving an issue report (and optionally filing on GitHub)."""

    status: str
    issue_id: str
    markdown_path: str
    json_path: str
    markdown: str
    github_issue_url: Optional[str] = None
    github_new_issue_url: str


def _render_markdown(payload: IssueReportRequest, issue_id: str, created_at: str) -> str:
    """Format the structured issue payload as a clean Markdown report."""
    lines: list[str] = [
        f"# {payload.title}",
        "",
        f"- **Report ID:** `{issue_id}`",
        f"- **Created (UTC):** `{created_at}`",
    ]
    if payload.workspace_id:
        lines.append(f"- **Workspace ID:** `{payload.workspace_id}`")
    if payload.step_title or payload.step_number is not None:
        step_label = payload.step_title or f"Step {payload.step_number}"
        lines.append(f"- **Pipeline Step:** {step_label}")
    if payload.command:
        lines.append(f"- **Command:** `{payload.command}`")
    if payload.exit_code_text:
        lines.append(f"- **Exit Status:** `{payload.exit_code_text}`")
    if payload.file_path is not None:
        lines.append(f"- **File:** `{payload.file_path or '(unscoped / project-level)'}`")

    if payload.user_note.strip():
        lines.extend([
            "",
            "## User Note",
            "",
            payload.user_note.strip(),
        ])

    if payload.diagnostic:
        lines.extend([
            "",
            "## Diagnostic",
            "",
            "```json",
            json.dumps(payload.diagnostic, indent=2, ensure_ascii=False),
            "```",
        ])

    if payload.raw_output:
        lines.extend([
            "",
            "## Raw CLI Output",
            "",
            "```",
            payload.raw_output[:4000],
            "```",
        ])

    if payload.logs:
        lines.extend([
            "",
            "## Command Output Logs",
            "",
            "```",
            "\n".join(payload.logs[:200]),
            "```",
        ])

    return "\n".join(lines) + "\n"


def _build_github_new_issue_url(repo: str, title: str, markdown: str) -> str:
    """Build a pre-filled GitHub new-issue URL within safe URL length bounds."""
    body = markdown
    if len(body) > 5500:
        body = body[:5500] + "\n\n... (truncated; full report saved locally)"
    params = urllib.parse.urlencode({"title": title, "body": body})
    return f"https://github.com/{repo}/issues/new?{params}"


def _create_github_issue(repo: str, token: str, title: str, body: str) -> Optional[str]:
    """Create a GitHub issue via REST API when a server token is configured."""
    url = f"https://api.github.com/repos/{repo}/issues"
    data = json.dumps({
        "title": title,
        "body": body,
        "labels": ["bug", "diagnostics"],
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "rhp-migrate-ai",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            resp_data = json.loads(resp.read().decode("utf-8"))
            return resp_data.get("html_url")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
        logger.warning("GitHub issue creation failed (saved locally instead): %s", exc)
        return None


@router.post("/issues/report", response_model=IssueReportResponse)
async def report_issue(payload: IssueReportRequest) -> IssueReportResponse:
    """Persist an unclear diagnostic / CLI output report as Markdown + JSON."""
    now = datetime.now(timezone.utc)
    ts_slug = now.strftime("%Y%m%d-%H%M%S")
    issue_id = f"issue-{ts_slug}-{uuid.uuid4().hex[:6]}"
    created_at = now.isoformat()

    markdown = _render_markdown(payload, issue_id, created_at)

    issues_dir = get_issues_dir()
    issues_dir.mkdir(parents=True, exist_ok=True)
    md_path = issues_dir / f"{issue_id}.md"
    json_path = issues_dir / f"{issue_id}.json"

    md_path.write_text(markdown, encoding="utf-8")
    record = {
        "issue_id": issue_id,
        "created_at": created_at,
        **payload.model_dump(),
    }
    json_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    repo = os.environ.get("RHP_GITHUB_REPO", DEFAULT_GITHUB_REPO).strip() or DEFAULT_GITHUB_REPO
    token = (os.environ.get("RHP_GITHUB_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    github_issue_url: Optional[str] = None
    if token:
        github_issue_url = _create_github_issue(repo, token, payload.title, markdown)

    github_new_issue_url = _build_github_new_issue_url(repo, payload.title, markdown)

    return IssueReportResponse(
        status="created" if github_issue_url else "saved",
        issue_id=issue_id,
        markdown_path=str(md_path),
        json_path=str(json_path),
        markdown=markdown,
        github_issue_url=github_issue_url,
        github_new_issue_url=github_new_issue_url,
    )
