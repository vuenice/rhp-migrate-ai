"""Deterministic bridge invoking the native RHP binary via CLI subprocess."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
from typing import Any, AsyncIterator, Optional, Sequence, Union

from pydantic import BaseModel, ConfigDict, Field, model_validator

RHP_BIN_ENV_VAR = "RHP_BIN_PATH"


class RhpError(Exception):
    """Base exception for RHP engine errors."""


class RhpNotFoundError(RhpError, FileNotFoundError):
    """Raised when the native rhp executable cannot be located."""


class RhpExecutionError(RhpError):
    """Raised when the rhp subprocess command terminates unexpectedly."""

    def __init__(
        self,
        message: str,
        returncode: int,
        cmd: Sequence[str],
        stdout: str = "",
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.cmd = list(cmd)
        self.stdout = stdout
        self.stderr = stderr


class RhpManifestNotFoundError(RhpError, FileNotFoundError):
    """Raised when rhp.toml manifest is missing at project root for single-file migration."""


# ---------------------------------------------------------------------------
# Pydantic models for `rhp migrate` output
# ---------------------------------------------------------------------------

class MigrateFileResult(BaseModel):
    """Per-file migration metrics and diagnostics from rhp migrate."""

    model_config = ConfigDict(extra="ignore")

    file_path: str = Field(..., description="Target file path")
    modified: bool = Field(False, description="True if modifications were made")
    added_lines: list[str] = Field(default_factory=list, description="Lines added during migration")
    cookie_set_count: int = Field(0, description="Number of cookie set upgrades")
    global_replace_count: int = Field(0, description="Number of global/superglobal replacements")
    dot_concat_count: int = Field(0, description="Number of string concatenation operator upgrades")
    php_tag_removed: bool = Field(False, description="True if PHP opening/closing tags were removed")
    curl_migrated_count: int = Field(0, description="Number of cURL calls upgraded to Http facade")
    curl_multi_count: int = Field(0, description="Number of curl_multi calls flagged")
    heredoc_count: int = Field(0, description="Number of heredoc constructs migrated")
    declare_count: int = Field(0, description="Number of declare() directives removed")
    error_reporting_count: int = Field(0, description="Number of error_reporting() calls removed")
    ini_set_count: int = Field(0, description="Number of ini_set() calls commented out")
    cast_count: int = Field(0, description="Number of type casts converted to functional form")
    list_destructure_count: int = Field(0, description="Number of list() destructuring constructs converted")
    foreach_count: int = Field(0, description="Number of foreach loops converted to for-in")
    get_replace_count: int = Field(0, description="Number of $_GET access replacements")
    post_replace_count: int = Field(0, description="Number of $_POST access replacements")
    error_suppress_count: int = Field(0, description="Number of @ error suppression operators removed")
    var_dump_count: int = Field(0, description="Number of var_dump/var_export calls replaced with dd()")
    strict_eq_count: int = Field(0, description="Number of strict equality operators replaced")
    byte_param_count: int = Field(0, description="Number of binary parameter types inferred as byte")
    named_arg_count: int = Field(0, description="Number of named arguments converted to positional")
    param_order_count: int = Field(0, description="Number of parameter order declarations fixed")
    void_return_count: int = Field(0, description="Number of void return types stripped")
    legacy_include_count: int = Field(0, description="Number of standalone include/require statements removed")
    ob_rewritten_count: int = Field(0, description="Number of output buffering blocks rewritten")
    echo_response_count: int = Field(0, description="Number of controller echo calls converted to Response returns")
    rade_directive_count: int = Field(0, description="Number of PHP template tags converted to Rade directives")
    errors: list[str] = Field(default_factory=list, description="File-level migration errors")
    warnings: list[str] = Field(default_factory=list, description="File-level warnings")



class MigrateReport(BaseModel):
    """Aggregate migration report produced by `rhp migrate --format=json`."""

    model_config = ConfigDict(extra="ignore")

    files_scanned: int = Field(0, description="Total number of files inspected")
    files_modified: int = Field(0, description="Number of files modified or needing modification")
    results: list[MigrateFileResult] = Field(default_factory=list, description="Per-file migration results")
    errors: list[str] = Field(default_factory=list, description="Top-level migration errors")
    warnings: list[str] = Field(default_factory=list, description="Top-level migration warnings")

    @property
    def success(self) -> bool:
        """True if migration report is present and valid."""
        return True

    def get_file_result(self, file_path: Union[str, Path]) -> Optional[MigrateFileResult]:
        """Lookup result for a specific file path."""
        target = str(file_path)
        resolved_target = Path(file_path).resolve() if Path(file_path).exists() else None
        for res in self.results:
            if res.file_path == target:
                return res
            if resolved_target and Path(res.file_path).exists():
                if Path(res.file_path).resolve() == resolved_target:
                    return res
        return None


# ---------------------------------------------------------------------------
# Pydantic models for `rhp check` output
# ---------------------------------------------------------------------------

class DiagnosticPosition(BaseModel):
    """1-based line/col position and 0-based byte offset."""

    model_config = ConfigDict(extra="ignore")

    line: int = Field(1, description="1-indexed line number")
    col: int = Field(1, description="1-indexed column number")
    byte: Optional[int] = Field(None, description="0-indexed byte offset")


class DiagnosticSpan(BaseModel):
    """Source file span."""

    model_config = ConfigDict(extra="ignore")

    file: str = Field("", description="File path")
    start: DiagnosticPosition = Field(default_factory=DiagnosticPosition, description="Start position")
    end: DiagnosticPosition = Field(default_factory=DiagnosticPosition, description="End position")


class DiagnosticLabel(BaseModel):
    """Visual span label for diagnostic rendering."""

    model_config = ConfigDict(extra="ignore")

    span: dict[str, Any] = Field(default_factory=dict, description="Span coordinates")
    text: str = Field("", description="Label text")
    primary: bool = Field(False, description="True if primary error site")


class SnippetMarker(BaseModel):
    """Column span marker."""

    model_config = ConfigDict(extra="ignore")

    col: int = Field(1, description="Marker column")
    len: int = Field(1, description="Marker length")


class SnippetLine(BaseModel):
    """Source code snippet line."""

    model_config = ConfigDict(extra="ignore")

    line: int = Field(1, description="Line number")
    text: str = Field("", description="Line text")
    marker: Optional[SnippetMarker] = Field(None, description="Underline marker")


class DiagnosticEdit(BaseModel):
    """Text replacement edit for automatic fix suggestions."""

    model_config = ConfigDict(extra="ignore")

    start: dict[str, Any] = Field(default_factory=dict)
    end: dict[str, Any] = Field(default_factory=dict)
    replacement: str = Field("")


class DiagnosticSuggestion(BaseModel):
    """Suggested code fix or guidance."""

    model_config = ConfigDict(extra="ignore")

    message: str = Field("", description="Suggestion description")
    applicability: Optional[str] = Field(None, description="machine_applicable, maybe_incorrect, etc.")
    edits: list[DiagnosticEdit] = Field(default_factory=list, description="Replacement edits")


class CompilerDiagnostic(BaseModel):
    """Single compiler error, warning, or diagnostic emitted by `rhp check`."""

    model_config = ConfigDict(extra="ignore")

    level: str = Field("error", description="Diagnostic severity: error, warning, internal_error, note, help")
    code: str = Field("", description="Diagnostic code (e.g. RHP0102)")
    message: str = Field("", description="Primary diagnostic message")
    span: Optional[DiagnosticSpan] = Field(None, description="Source span")
    found: Optional[str] = Field(None, description="Unexpected token found")
    expected: Optional[list[str]] = Field(None, description="Expected token types")
    labels: list[DiagnosticLabel] = Field(default_factory=list, description="Secondary annotations")
    snippet: list[SnippetLine] = Field(default_factory=list, description="Source code snippet")
    suggestions: list[DiagnosticSuggestion] = Field(default_factory=list, description="Suggested fixes")
    explain: Optional[str] = Field(None, description="rhp explain command")
    rendered: Optional[str] = Field(None, description="Human formatted diagnostic message")

    @property
    def file(self) -> str:
        """Source file containing the diagnostic."""
        return self.span.file if self.span else ""

    @property
    def line(self) -> int:
        """1-indexed starting line number."""
        return self.span.start.line if self.span else 1

    @property
    def column(self) -> int:
        """1-indexed starting column number."""
        return self.span.start.col if self.span else 1

    @property
    def end_line(self) -> int:
        """1-indexed ending line number."""
        return self.span.end.line if self.span else 1

    @property
    def end_column(self) -> int:
        """1-indexed ending column number."""
        return self.span.end.col if self.span else 1


class CheckReport(BaseModel):
    """Aggregate check report produced by `rhp check --format=json`."""

    model_config = ConfigDict(extra="ignore")

    target_path: str = Field("", description="Path checked")
    status: str = Field("ok", description="Overall check status (ok or error)")
    errors: int = Field(0, description="Total compiler errors")
    warnings: int = Field(0, description="Total compiler warnings")
    diagnostics: list[CompilerDiagnostic] = Field(default_factory=list, description="Parsed compiler diagnostics")

    @property
    def has_errors(self) -> bool:
        """True if any error or internal error diagnostics were found."""
        return self.errors > 0 or any(
            d.level in ("error", "internal_error") for d in self.diagnostics
        )

    @property
    def has_warnings(self) -> bool:
        """True if any warnings were found."""
        return self.warnings > 0 or any(d.level == "warning" for d in self.diagnostics)

    @property
    def error_diagnostics(self) -> list[CompilerDiagnostic]:
        """Filter diagnostics for errors only."""
        return [d for d in self.diagnostics if d.level in ("error", "internal_error")]

    @property
    def warning_diagnostics(self) -> list[CompilerDiagnostic]:
        """Filter diagnostics for warnings only."""
        return [d for d in self.diagnostics if d.level == "warning"]


class BuildDiagnostic(CompilerDiagnostic):
    """Single compiler error, warning, or diagnostic emitted by `rhp build`."""


class BuildReport(CheckReport):
    """Aggregate build report produced by `rhp build --format=json`."""


# ---------------------------------------------------------------------------
# Pydantic models for `rhp lint` output
# ---------------------------------------------------------------------------

class LintDiagnostic(BaseModel):
    """Diagnostic item produced by `rhp lint --format=json` or `--format=ndjson`."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    file: str = Field("", description="Target file path")
    line: int = Field(1, description="Line number")
    column: int = Field(1, description="Column number")
    rule_id: str = Field("", description="Lint rule ID")
    message: str = Field("", description="Lint message")
    severity: str = Field("warning", description="Severity (warning/error/info)")
    auto_fixable: bool = Field(False, description="True if lint rule can be auto-fixed")
    fix_diff: Optional[str] = Field(None, description="Suggested auto-fix patch if available")

    @model_validator(mode="before")
    @classmethod
    def _normalize_rhp_lint_fields(cls, data: Any) -> Any:
        """Map native `rhp lint` fields (`code`, `level`, `col`) to `LintDiagnostic`."""
        if not isinstance(data, dict):
            return data
        out = dict(data)
        if not out.get("rule_id") and out.get("code"):
            out["rule_id"] = out["code"]
        if not out.get("severity") and out.get("level"):
            out["severity"] = out["level"]
        if "column" not in out and "col" in out:
            out["column"] = out["col"]
        return out


class LintReport(BaseModel):
    """Aggregate lint report produced by `rhp lint --format=json`."""

    model_config = ConfigDict(extra="ignore")

    target_path: str = Field("", description="Path linted")
    status: str = Field("ok", description="Overall lint status (ok or error)")
    errors: int = Field(0, description="Total lint errors")
    warnings: int = Field(0, description="Total lint warnings")
    diagnostics: list[LintDiagnostic] = Field(default_factory=list, description="Parsed lint diagnostics")
    raw_output: Optional[str] = Field(None, description="Raw stdout/stderr from rhp lint")

    @property
    def has_errors(self) -> bool:
        return self.errors > 0 or any(d.severity in ("error", "fatal") for d in self.diagnostics)

    @property
    def has_warnings(self) -> bool:
        return self.warnings > 0 or any(d.severity == "warning" for d in self.diagnostics)


# ---------------------------------------------------------------------------
# Binary Locator
# ---------------------------------------------------------------------------

def find_rhp_binary(custom_path: Optional[Union[str, Path]] = None) -> Optional[Path]:
    """Auto-locate the rhp binary.

    Lookup resolution priority:
    1. Explicit custom_path argument (if provided and valid).
    2. Environment variable RHP_BIN_PATH.
    3. System PATH lookup via shutil.which('rhp').
    4. Common fallback user/system locations (~/.cargo/bin/rhp, /usr/local/bin/rhp, /usr/bin/rhp).

    Args:
        custom_path: Optional explicit binary path override.

    Returns:
        Path to existing rhp executable, or None if not found.
    """
    if custom_path is not None:
        p = Path(custom_path).expanduser()
        if p.is_file() and os.access(p, os.X_OK):
            return p.resolve()
        if p.exists() and p.is_file():
            return p.resolve()

    # 2. Check RHP_BIN_PATH environment variable
    env_bin = os.environ.get(RHP_BIN_ENV_VAR)
    if env_bin:
        p = Path(env_bin).expanduser()
        if p.is_file():
            return p.resolve()

    # 3. Check system PATH
    which_bin = shutil.which("rhp")
    if which_bin:
        p = Path(which_bin)
        try:
            resolved = p.resolve()
            if resolved.is_file():
                return resolved
        except (OSError, RuntimeError):
            pass

    # 4. Check common locations
    candidate_paths = [
        Path(__file__).resolve().parent.parent.parent / "bin" / "rhp",
        Path.home() / ".cargo" / "bin" / "rhp",
        Path("/usr/local/bin/rhp"),
        Path("/usr/bin/rhp"),
    ]
    for candidate in candidate_paths:
        try:
            if candidate.is_file():
                resolved = candidate.resolve()
                if resolved.is_file():
                    return resolved
        except (OSError, RuntimeError):
            continue

    return None


def get_rhp_binary(custom_path: Optional[Union[str, Path]] = None) -> Path:
    """Locate rhp executable or raise RhpNotFoundError.

    Args:
        custom_path: Optional explicit binary path override.

    Returns:
        Path to rhp executable.

    Raises:
        RhpNotFoundError: When rhp cannot be located.
    """
    binary = find_rhp_binary(custom_path)
    if binary is None:
        raise RhpNotFoundError(
            "The native 'rhp' executable was not found. Please install RHP, ensure it is in your "
            f"$PATH, or set the ${RHP_BIN_ENV_VAR} environment variable."
        )
    return binary


# ---------------------------------------------------------------------------
# Execution Functions
# ---------------------------------------------------------------------------

def find_project_root(start_path: Union[str, Path]) -> Path:
    """Locate project root by searching upwards for rhp.toml, composer.json, or .git.

    If none found, returns the directory of start_path (or start_path itself if a directory).
    """
    p = Path(start_path).resolve()
    current = p if p.is_dir() else p.parent
    for parent in [current] + list(current.parents):
        if (parent / "rhp.toml").is_file() or (parent / "composer.json").is_file() or (parent / ".git").is_dir():
            return parent
    return current


def has_rhp_manifest(project_root: Union[str, Path]) -> bool:
    """Return True if rhp.toml exists in the given directory."""
    root = Path(project_root).resolve()
    return (root / "rhp.toml").is_file()


def create_default_rhp_toml(
    project_root: Union[str, Path],
    package_name: Optional[str] = None,
    psr4_mappings: Optional[dict[str, str]] = None,
) -> Path:
    """Create a standard starter rhp.toml manifest in project_root.

    If composer.json is present, inherits package name and PSR-4 autoload rules.
    """
    root = Path(project_root).resolve()
    target = root / "rhp.toml"
    if target.exists():
        return target

    name = package_name or root.name or "app"
    psr4 = psr4_mappings or {}

    composer_path = root / "composer.json"
    if composer_path.is_file():
        try:
            with open(composer_path, encoding="utf-8") as f:
                cdata = json.load(f)
            if not package_name and cdata.get("name"):
                name = cdata["name"]
            if not psr4 and "autoload" in cdata and "psr-4" in cdata["autoload"]:
                psr4 = cdata["autoload"]["psr-4"]
        except Exception:
            pass

    if not psr4:
        if (root / "app").is_dir():
            psr4 = {"App\\": "app/"}
        elif (root / "src").is_dir():
            psr4 = {"App\\": "src/"}
        else:
            psr4 = {"App\\": "./"}

    def _toml_esc(s: str) -> str:
        return s.replace("\\", "\\\\")

    psr4_formatted = ", ".join(f'"{_toml_esc(k)}" = "{v}"' for k, v in psr4.items())
    toml_content = f"""[package]
name = "{name}"
version = "0.1.0"
type = "rhp"

[autoload]
psr-4 = {{ {psr4_formatted} }}

[server]
host = "127.0.0.1"
port = 8080

[logging]
level = "debug"
format = "pretty"
"""
    target.write_text(toml_content, encoding="utf-8")
    return target


def _build_migrate_cmd(
    path: Union[str, Path],
    *,
    dry_run: bool = False,
    php_version: int = 7,
    bin_path: Optional[Union[str, Path]] = None,
    file_path: Optional[Union[str, Path]] = None,
    project_root: Optional[Union[str, Path]] = None,
    require_manifest: bool = False,
    stream: bool = False,
) -> list[str]:
    """Construct the `rhp migrate` CLI argument vector."""
    rhp_bin = get_rhp_binary(bin_path)

    is_single_file = False
    target_file: Optional[Path] = None

    if file_path is not None:
        is_single_file = True
        target_file = Path(file_path)
    else:
        p = Path(path)
        if p.is_file() or str(path).lower().endswith((".php", ".phtml", ".rhp")):
            is_single_file = True
            target_file = p

    cmd: list[str] = [str(rhp_bin), "migrate"]

    if is_single_file and target_file is not None:
        root = Path(project_root) if project_root else find_project_root(target_file)
        if require_manifest and not has_rhp_manifest(root):
            raise RhpManifestNotFoundError(
                f"'rhp.toml' manifest not found at project root '{root}'. "
                f"Single-file migration ('rhp migrate --file=...') requires 'rhp.toml' "
                f"at the project root to resolve namespaces and typing contracts. "
                f"Please run 'rhp init' or create 'rhp.toml' first."
            )
        cmd.append(f"--file={target_file}")
    else:
        target_dir = Path(path)
        cmd.append(str(target_dir))

    cmd.append("--stream" if stream else "--format=json")
    cmd.append(f"--php-version={php_version}")
    if dry_run:
        cmd.append("--dry-run")

    return cmd


def run_migrate(
    path: Union[str, Path],
    dry_run: bool = False,
    php_version: int = 7,
    bin_path: Optional[Union[str, Path]] = None,
    file_path: Optional[Union[str, Path]] = None,
    project_root: Optional[Union[str, Path]] = None,
    require_manifest: bool = False,
) -> MigrateReport:
    """Execute `rhp migrate` and parse the output.

    Semantics:
    - `rhp migrate` only runs on a project (directory).
    - To run on a particular file, `--file=<PATH>` must be provided.
    - Single-file migration requires `rhp.toml` at the project root to provide
      typing and namespace context.

    Args:
        path: Target file or project directory. If a file is passed or file_path
              is provided, executes in single-file mode with --file=<path>.
        dry_run: If True, executes dry run (--dry-run) without writing changes to disk.
        php_version: Source PHP version (7 or 8). Default is 7.
        bin_path: Optional custom path to the rhp binary.
        file_path: Optional explicit single file path to migrate with --file.
        project_root: Optional explicit project root directory.
        require_manifest: If True, raises RhpManifestNotFoundError if rhp.toml is missing.

    Returns:
        MigrateReport containing files scanned, modified, and per-file transform details.

    Raises:
        RhpNotFoundError: If rhp binary cannot be found.
        RhpManifestNotFoundError: If rhp.toml is missing when migrating a single file and require_manifest=True.
        RhpExecutionError: If rhp returns a non-zero exit code and produces no valid report.
    """
    cmd = _build_migrate_cmd(
        path,
        dry_run=dry_run,
        php_version=php_version,
        bin_path=bin_path,
        file_path=file_path,
        project_root=project_root,
        require_manifest=require_manifest,
        stream=False,
    )

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    stdout = proc.stdout.strip()
    if not stdout:
        if proc.returncode != 0:
            raise RhpExecutionError(
                f"rhp migrate failed with exit code {proc.returncode}: {proc.stderr}",
                returncode=proc.returncode,
                cmd=cmd,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )
        return MigrateReport(files_scanned=0, files_modified=0)

    try:
        data = json.loads(stdout)
        return MigrateReport.model_validate(data)
    except json.JSONDecodeError as exc:
        if proc.returncode != 0:
            raise RhpExecutionError(
                f"rhp migrate failed with exit code {proc.returncode}: {proc.stderr or stdout}",
                returncode=proc.returncode,
                cmd=cmd,
                stdout=proc.stdout,
                stderr=proc.stderr,
            ) from exc
        raise RhpExecutionError(
            f"Failed to parse JSON output from rhp migrate: {exc}\nOutput: {stdout[:200]}",
            returncode=proc.returncode,
            cmd=cmd,
            stdout=proc.stdout,
            stderr=proc.stderr,
        ) from exc


def run_check(
    path: Union[str, Path],
    bin_path: Optional[Union[str, Path]] = None,
) -> CheckReport:
    """Execute `rhp check <path> --format=json` and parse the compiler diagnostics.

    Args:
        path: Target file or directory to check.
        bin_path: Optional custom path to the rhp binary.

    Returns:
        CheckReport containing compiler errors, warnings, and line spans.

    Raises:
        RhpNotFoundError: If rhp binary cannot be found.
        RhpExecutionError: If rhp crashes or terminates with internal error code (2).
    """
    rhp_bin = get_rhp_binary(bin_path)
    target = Path(path)

    cmd = [
        str(rhp_bin),
        "check",
        str(target),
        "--format=json",
    ]

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    # Note: Exit code 1 signifies syntax/type check errors in checked files, which is expected.
    # Exit code 2 signifies internal compiler panic / file read failure.
    stdout = proc.stdout.strip()
    if proc.returncode >= 2 and not stdout:
        raise RhpExecutionError(
            f"rhp check internal error (exit code {proc.returncode}): {proc.stderr}",
            returncode=proc.returncode,
            cmd=cmd,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )

    diagnostics: list[CompilerDiagnostic] = []
    errors = 0
    warnings = 0
    status = "ok"

    if stdout:
        # rhp check --format=json outputs NDJSON (newline-delimited JSON)
        for line in stdout.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            try:
                item = json.loads(line_str)
            except json.JSONDecodeError:
                continue

            if not isinstance(item, dict):
                continue

            # Summary terminator record
            if item.get("level") == "summary":
                errors = item.get("errors", errors)
                warnings = item.get("warnings", warnings)
                status = item.get("status", status)
                continue

            try:
                diag = CompilerDiagnostic.model_validate(item)
                diagnostics.append(diag)
            except Exception:
                continue

    # Fallback counts if summary record was omitted
    if errors == 0 and warnings == 0 and diagnostics:
        errors = sum(1 for d in diagnostics if d.level in ("error", "internal_error"))
        warnings = sum(1 for d in diagnostics if d.level == "warning")
        status = "error" if errors > 0 else "ok"

    return CheckReport(
        target_path=str(target),
        status=status,
        errors=errors,
        warnings=warnings,
        diagnostics=diagnostics,
    )


def run_build(
    path: Union[str, Path],
    bin_path: Optional[Union[str, Path]] = None,
    args: Optional[Sequence[str]] = None,
) -> BuildReport:
    """Execute `rhp build <path> --format=json` and parse compiler build diagnostics.

    Args:
        path: Target file or directory to build.
        bin_path: Optional custom path to the rhp binary.
        args: Optional additional arguments.

    Returns:
        BuildReport containing compiler errors, warnings, and file diagnostics.

    Raises:
        RhpNotFoundError: If rhp binary cannot be found.
        RhpExecutionError: If rhp crashes or terminates with internal error code.
    """
    rhp_bin = get_rhp_binary(bin_path)
    target = Path(path)

    cmd = [
        str(rhp_bin),
        "build",
        str(target),
        "--format=json",
    ]
    if args:
        cmd.extend(args)

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    if proc.returncode != 0 and ("Unknown command" in proc.stderr or "Unknown command" in proc.stdout):
        check_rep = run_check(target, bin_path=rhp_bin)
        return BuildReport(
            target_path=check_rep.target_path,
            status=check_rep.status,
            errors=check_rep.errors,
            warnings=check_rep.warnings,
            diagnostics=check_rep.diagnostics,
        )

    stdout = proc.stdout.strip()
    if proc.returncode >= 2 and not stdout:
        raise RhpExecutionError(
            f"rhp build internal error (exit code {proc.returncode}): {proc.stderr}",
            returncode=proc.returncode,
            cmd=cmd,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )

    diagnostics: list[CompilerDiagnostic] = []
    errors = 0
    warnings = 0
    status = "ok"

    if stdout:
        for line in stdout.splitlines():
            line_str = line.strip()
            if not line_str:
                continue
            try:
                item = json.loads(line_str)
            except json.JSONDecodeError:
                continue

            if not isinstance(item, dict):
                continue

            if item.get("level") == "summary":
                errors = item.get("errors", errors)
                warnings = item.get("warnings", warnings)
                status = item.get("status", status)
                continue

            try:
                diag = CompilerDiagnostic.model_validate(item)
                diagnostics.append(diag)
            except Exception:
                continue

    if errors == 0 and warnings == 0 and diagnostics:
        errors = sum(1 for d in diagnostics if d.level in ("error", "internal_error"))
        warnings = sum(1 for d in diagnostics if d.level == "warning")
        status = "error" if errors > 0 else "ok"

    return BuildReport(
        target_path=str(target),
        status=status,
        errors=errors,
        warnings=warnings,
        diagnostics=diagnostics,
    )


def run_lint(
    path: Union[str, Path],
    bin_path: Optional[Union[str, Path]] = None,
    fix: bool = False,
) -> LintReport:
    """Execute `rhp lint <path> --format=json` and parse the lint diagnostics.

    Args:
        path: Target file or directory to lint.
        bin_path: Optional custom path to the rhp binary.
        fix: If True, pass --fix flag to attempt automatic lint fixing.

    Returns:
        LintReport containing lint errors, warnings, and suggested fixes.

    Raises:
        RhpNotFoundError: If rhp binary cannot be found.
        RhpExecutionError: If rhp crashes or terminates with internal error code.
    """
    rhp_bin = get_rhp_binary(bin_path)
    target = Path(path)

    cmd = [
        str(rhp_bin),
        "lint",
        str(target),
        "--format=json",
    ]
    if fix:
        cmd.append("--fix")

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )

    stdout = proc.stdout.strip()
    if proc.returncode >= 2 and not stdout:
        raise RhpExecutionError(
            f"rhp lint internal error (exit code {proc.returncode}): {proc.stderr}",
            returncode=proc.returncode,
            cmd=cmd,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )

    diagnostics: list[LintDiagnostic] = []
    raw_output = stdout or proc.stderr.strip() or None

    if stdout:
        try:
            data = json.loads(stdout)
            if isinstance(data, dict):
                if "diagnostics" in data:
                    report = LintReport.model_validate(data)
                    report.raw_output = raw_output
                    return report
                for alt_key in ("issues", "results", "warnings", "errors"):
                    if isinstance(data.get(alt_key), list):
                        for item in data[alt_key]:
                            if isinstance(item, dict) and _looks_like_lint_diag(item):
                                diagnostics.append(LintDiagnostic.model_validate(item))
                        break
                else:
                    if _looks_like_lint_diag(data):
                        diagnostics.append(LintDiagnostic.model_validate(data))
            elif isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and _looks_like_lint_diag(item):
                        diagnostics.append(LintDiagnostic.model_validate(item))
        except json.JSONDecodeError:
            for line in stdout.splitlines():
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    item = json.loads(line_str)
                    if isinstance(item, dict) and _looks_like_lint_diag(item):
                        diagnostics.append(LintDiagnostic.model_validate(item))
                except json.JSONDecodeError:
                    continue

    if proc.returncode != 0 and not diagnostics:
        fallback_msg = (proc.stderr.strip() or stdout or f"rhp lint exited with code {proc.returncode}")[:500]
        diagnostics.append(
            LintDiagnostic(
                file="",
                line=1,
                column=1,
                rule_id="RHP-LINT",
                message=fallback_msg,
                severity="warning" if proc.returncode == 1 else "error",
            )
        )

    return _build_lint_report(str(target), diagnostics, raw_output=raw_output)


def _looks_like_lint_diag(d: dict[str, Any]) -> bool:
    """Return True if a parsed JSON object represents a lint diagnostic rather than a lifecycle event."""
    if d.get("level") == "summary":
        return False
    if "event" in d:
        return d.get("event") == "diagnostic" or any(
            k in d for k in ("message", "code", "rule_id")
        )
    return any(k in d for k in ("message", "file", "rule_id", "code"))


def _build_lint_report(
    target_path: str,
    diagnostics: list[LintDiagnostic],
    raw_output: Optional[str] = None,
) -> LintReport:
    """Aggregate a list of `LintDiagnostic` items into a `LintReport`."""
    errors = sum(1 for d in diagnostics if d.severity in ("error", "fatal"))
    warnings = sum(1 for d in diagnostics if d.severity == "warning")
    return LintReport(
        target_path=target_path,
        status="error" if errors > 0 else "ok",
        errors=errors,
        warnings=warnings,
        diagnostics=diagnostics,
        raw_output=raw_output,
    )


async def _terminate_process(proc: asyncio.subprocess.Process) -> None:
    """Gracefully terminate a subprocess, escalating to SIGKILL if needed."""
    if proc.returncode is not None:
        return
    try:
        proc.terminate()
        await asyncio.wait_for(proc.wait(), timeout=2.0)
    except (asyncio.TimeoutError, ProcessLookupError):
        try:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass


async def _stream_ndjson_subprocess(
    cmd: Sequence[str],
    *,
    cwd: Optional[Union[str, Path]] = None,
    cancel_event: Optional[asyncio.Event] = None,
) -> AsyncIterator[dict[str, Any]]:
    """Spawn a CLI subprocess via `asyncio.create_subprocess_exec` and yield parsed NDJSON/log events."""
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(cwd) if cwd else None,
    )

    stderr_task: Optional[asyncio.Task[bytes]] = (
        asyncio.create_task(proc.stderr.read()) if proc.stderr else None
    )

    try:
        while proc.stdout is not None:
            if cancel_event is not None and cancel_event.is_set():
                await _terminate_process(proc)
                yield {"type": "cancelled"}
                return

            read_task = asyncio.create_task(proc.stdout.readline())
            if cancel_event is not None:
                cancel_task = asyncio.create_task(cancel_event.wait())
                done, pending = await asyncio.wait(
                    {read_task, cancel_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for p in pending:
                    p.cancel()
                    try:
                        await p
                    except asyncio.CancelledError:
                        pass

                if cancel_task in done and cancel_event.is_set():
                    await _terminate_process(proc)
                    yield {"type": "cancelled"}
                    return
                raw_line = read_task.result()
            else:
                raw_line = await read_task

            if not raw_line:
                break

            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue

            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    yield {"type": "event", "data": parsed, "raw": line}
                    continue
            except json.JSONDecodeError:
                pass

            yield {"type": "log", "line": line}

        returncode = await proc.wait()
        stderr_bytes = await stderr_task if stderr_task is not None else b""
        stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
        yield {"type": "exit", "returncode": returncode, "stderr": stderr_text}
    finally:
        if stderr_task is not None and not stderr_task.done():
            stderr_task.cancel()
            try:
                await stderr_task
            except (asyncio.CancelledError, Exception):
                pass
        await _terminate_process(proc)


async def stream_lint(
    path: Union[str, Path],
    *,
    bin_path: Optional[Union[str, Path]] = None,
    fix: bool = False,
    cancel_event: Optional[asyncio.Event] = None,
) -> AsyncIterator[dict[str, Any]]:
    """Execute `rhp lint <path> --format=ndjson` asynchronously and yield live events."""
    rhp_bin = get_rhp_binary(bin_path)
    target = Path(path)

    cmd = [
        str(rhp_bin),
        "lint",
        str(target),
        "--format=ndjson",
    ]
    if fix:
        cmd.append("--fix")

    diagnostics: list[LintDiagnostic] = []
    raw_lines: list[str] = []
    summary_meta: dict[str, Any] = {}

    async for item in _stream_ndjson_subprocess(cmd, cancel_event=cancel_event):
        kind = item["type"]
        if kind == "event":
            data = item["data"]
            raw_lines.append(item["raw"])
            if _looks_like_lint_diag(data):
                diag = LintDiagnostic.model_validate(data)
                diagnostics.append(diag)
                yield {
                    "type": "diagnostic",
                    "diagnostic": diag.model_dump(),
                    "raw": data,
                }
            else:
                if data.get("event") == "complete" or "summary" in data:
                    summary_meta.update(data)
                yield {
                    "type": "progress",
                    "event": data.get("event") or data.get("phase") or "status",
                    "data": data,
                }
        elif kind == "log":
            raw_lines.append(item["line"])
            yield item
        elif kind == "cancelled":
            yield item
            return
        elif kind == "exit":
            rc = item["returncode"]
            stderr_text = item["stderr"]
            raw_output = "\n".join(raw_lines) or stderr_text or None
            if rc >= 2 and not raw_lines:
                yield {
                    "type": "error",
                    "message": f"rhp lint internal error (exit code {rc}): {stderr_text}",
                    "returncode": rc,
                    "stderr": stderr_text,
                }
                return

            if rc != 0 and not diagnostics:
                fallback_msg = (
                    stderr_text or "\n".join(raw_lines) or f"rhp lint exited with code {rc}"
                )[:500]
                fallback_diag = LintDiagnostic(
                    file="",
                    line=1,
                    column=1,
                    rule_id="RHP-LINT",
                    message=fallback_msg,
                    severity="warning" if rc == 1 else "error",
                )
                diagnostics.append(fallback_diag)
                yield {
                    "type": "diagnostic",
                    "diagnostic": fallback_diag.model_dump(),
                    "raw": {"fallback": True},
                }

            report = _build_lint_report(str(target), diagnostics, raw_output=raw_output)
            yield {
                "type": "done",
                "report": report.model_dump(),
                "returncode": rc,
                "stderr": stderr_text,
                "summary": summary_meta,
            }


async def stream_migrate(
    path: Union[str, Path],
    *,
    dry_run: bool = False,
    php_version: int = 7,
    bin_path: Optional[Union[str, Path]] = None,
    file_path: Optional[Union[str, Path]] = None,
    project_root: Optional[Union[str, Path]] = None,
    require_manifest: bool = False,
    cancel_event: Optional[asyncio.Event] = None,
) -> AsyncIterator[dict[str, Any]]:
    """Execute `rhp migrate <path> --stream` asynchronously and yield live events."""
    cmd = _build_migrate_cmd(
        path,
        dry_run=dry_run,
        php_version=php_version,
        bin_path=bin_path,
        file_path=file_path,
        project_root=project_root,
        require_manifest=require_manifest,
        stream=True,
    )

    file_results: list[MigrateFileResult] = []
    raw_lines: list[str] = []
    files_scanned = 0
    files_modified = 0
    files_skipped = 0

    async for item in _stream_ndjson_subprocess(cmd, cancel_event=cancel_event):
        kind = item["type"]
        if kind == "event":
            data = item["data"]
            raw_lines.append(item["raw"])
            event_name = data.get("event")

            if "file_path" in data and ("errors" in data or "warnings" in data or "modified" in data):
                res = MigrateFileResult.model_validate(data)
                file_results.append(res)
                files_scanned += 1
                if res.modified:
                    files_modified += 1
                yield {"type": "file", "result": res.model_dump(), "raw": data}
            elif event_name in ("file_complete", "file_migrated") and "file" in data:
                files_scanned += 1
                if data.get("status") == "migrated" or data.get("modified"):
                    files_modified += 1
                yield {"type": "progress", "event": event_name, "data": data}
            else:
                if "files_scanned" in data:
                    files_scanned = int(data["files_scanned"])
                if "files_modified" in data:
                    files_modified = int(data["files_modified"])
                if "files_skipped" in data:
                    files_skipped = int(data["files_skipped"])
                yield {
                    "type": "progress",
                    "event": event_name or data.get("phase") or "status",
                    "data": data,
                }
        elif kind == "log":
            raw_lines.append(item["line"])
            yield item
        elif kind == "cancelled":
            yield item
            return
        elif kind == "exit":
            rc = item["returncode"]
            stderr_text = item["stderr"]
            if rc != 0 and not raw_lines:
                yield {
                    "type": "error",
                    "message": f"rhp migrate failed with exit code {rc}: {stderr_text}",
                    "returncode": rc,
                    "stderr": stderr_text,
                }
                return

            report = MigrateReport(
                files_scanned=files_scanned or len(file_results),
                files_modified=files_modified,
                files_skipped=files_skipped,
                results=file_results,
            )
            yield {
                "type": "done",
                "report": report.model_dump(),
                "returncode": rc,
                "stderr": stderr_text,
            }



def run_script(
    path: Union[str, Path],
    args: Optional[Sequence[str]] = None,
    bin_path: Optional[Union[str, Path]] = None,
    timeout: Optional[float] = None,
    cwd: Optional[Union[str, Path]] = None,
    env: Optional[dict[str, str]] = None,
) -> subprocess.CompletedProcess[str]:
    """Execute `rhp run <path> [args...]` via CLI subprocess.

    Args:
        path: Path to the RHP file to execute.
        args: Optional command line arguments to pass to the script.
        bin_path: Optional custom path to the rhp binary.
        timeout: Optional execution timeout in seconds.
        cwd: Optional working directory.
        env: Optional environment dictionary.

    Returns:
        subprocess.CompletedProcess containing stdout, stderr, and returncode.

    Raises:
        RhpNotFoundError: If rhp binary cannot be found.
    """
    rhp_bin = get_rhp_binary(bin_path)
    target = Path(path)

    cmd = [str(rhp_bin), "run", str(target)]
    if args:
        cmd.extend(args)

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        cwd=cwd,
        env=env,
        check=False,
    )


run_rhp = run_script


class RhpCli:
    """Object-oriented wrapper around the native RHP command-line interface."""

    def __init__(self, bin_path: Optional[Union[str, Path]] = None) -> None:
        self._custom_bin = bin_path

    @property
    def bin_path(self) -> Optional[Path]:
        """Resolved path to the rhp binary if found, or None."""
        return find_rhp_binary(self._custom_bin)

    def is_available(self) -> bool:
        """Check if the native rhp executable is installed and available."""
        return self.bin_path is not None

    def migrate(
        self,
        path: Union[str, Path],
        dry_run: bool = False,
        php_version: int = 7,
        file_path: Optional[Union[str, Path]] = None,
        require_manifest: bool = False,
    ) -> MigrateReport:
        """Execute `rhp migrate`."""
        return run_migrate(
            path=path,
            dry_run=dry_run,
            php_version=php_version,
            bin_path=self._custom_bin,
            file_path=file_path,
            require_manifest=require_manifest,
        )

    def lint(
        self,
        path: Union[str, Path],
        fix: bool = False,
    ) -> LintReport:
        """Execute `rhp lint`."""
        return run_lint(
            path=path,
            bin_path=self._custom_bin,
            fix=fix,
        )

    def build(
        self,
        path: Union[str, Path],
        args: Optional[Sequence[str]] = None,
    ) -> BuildReport:
        """Execute `rhp build`."""
        return run_build(
            path=path,
            bin_path=self._custom_bin,
            args=args,
        )

    def check(self, path: Union[str, Path]) -> CheckReport:
        """Execute `rhp check`."""
        return run_check(
            path=path,
            bin_path=self._custom_bin,
        )

    def run(
        self,
        path: Union[str, Path],
        args: Optional[Sequence[str]] = None,
        timeout: Optional[float] = None,
        cwd: Optional[Union[str, Path]] = None,
        env: Optional[dict[str, str]] = None,
    ) -> subprocess.CompletedProcess[str]:
        """Execute `rhp run`."""
        return run_script(
            path=path,
            args=args,
            bin_path=self._custom_bin,
            timeout=timeout,
            cwd=cwd,
            env=env,
        )

