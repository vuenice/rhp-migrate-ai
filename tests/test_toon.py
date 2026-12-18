"""Unit tests for TOON formatting helpers and AI Critic / Resolve integration."""

from __future__ import annotations

from pathlib import Path

from rhp_migrate.ai.critic import MigrationCritic
from rhp_migrate.ai.toon import format_errors_toon, to_toon
from rhp_migrate.engine.rhp_cli import LintDiagnostic, LintReport


def test_to_toon_tabular_and_list() -> None:
    payload = {
        "passed_files": ["myRelativeFilePath"],
        "lint_errors": [
            {
                "file_path": "myFailedFile",
                "error_code": "RHP-lint-001",
                "error_msg": "main linting error",
            },
            {
                "file_path": "myFailedFile",
                "error_code": "RHP-lint-002",
                "error_msg": "main linting error",
            },
        ],
    }

    expected = "\n".join([
        "passed_files[1]: myRelativeFilePath",
        "lint_errors[2]{file_path,error_code,error_msg}:",
        '  myFailedFile,RHP-lint-001,"main linting error"',
        '  myFailedFile,RHP-lint-002,"main linting error"',
    ])
    assert to_toon(payload) == expected


def test_format_errors_toon_includes_docs_url() -> None:
    output = format_errors_toon(
        [
            {
                "file_path": "myFailedFile",
                "error_code": "RHP-lint-001",
                "error_msg": "main linting error",
            },
            {
                "file_path": "myFailedFile",
                "error_code": "RHP-lint-002",
                "error_msg": "main linting error",
            },
        ],
        passed_files=["myRelativeFilePath"],
        error_key="lint_errors",
        docs_hint_code="RHP-lint-001",
    )

    expected = "\n".join([
        "for more info on errors visit respective url like http://vuenice.github.com/rhp/lint_errors/RHP-lint-001.md",
        "passed_files[1]: myRelativeFilePath",
        "lint_errors[2]{file_path,error_code,error_msg}:",
        '  myFailedFile,RHP-lint-001,"main linting error"',
        '  myFailedFile,RHP-lint-002,"main linting error"',
    ])
    assert output == expected


def test_critic_build_user_prompt_uses_toon_for_lint_errors() -> None:
    critic = MigrationCritic.__new__(MigrationCritic)
    lint_report = LintReport(
        diagnostics=[
            LintDiagnostic(
                file="src/Foo.rhp",
                line=10,
                column=2,
                rule_id="RHP-lint-001",
                severity="error",
                message="main linting error",
            )
        ]
    )
    prompt = critic.build_user_prompt(
        file_path=Path("src/Foo.rhp"),
        php_version="8.2",
        original_code="<?php echo 1;",
        migrated_code="echo(1);",
        final_code="echo(1);",
        lint_report=lint_report,
    )

    assert "http://vuenice.github.com/rhp/lint_errors/RHP-lint-001.md" in prompt
    assert "lint_errors[1]{file_path,error_code,error_msg}:" in prompt
    assert 'src/Foo.rhp,RHP-lint-001,"line 10:2 (error): main linting error"' in prompt
