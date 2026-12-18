"""Token-Oriented Object Notation (TOON) formatting helpers for LLM context."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

ERROR_DOCS_BASE_URL = "http://vuenice.github.com/rhp/lint_errors"


def _toon_scalar(value: Any, *, force_quote: bool = False) -> str:
    """Format a scalar value for TOON output."""
    if value is None:
        return '""' if force_quote else ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)

    text = str(value).replace("\r\n", " ").replace("\n", " ").strip()
    needs_quotes = (
        force_quote
        or text == ""
        or any(ch.isspace() or ch in ',":{}' for ch in text)
    )
    if needs_quotes:
        escaped = text.replace('"', '\\"')
        return f'"{escaped}"'
    return text


def to_toon(data: Any, *, indent: int = 0) -> str:
    """Serialize a Python dict/list structure into compact TOON format."""
    pad = " " * indent
    if isinstance(data, Mapping):
        lines: list[str] = []
        for key, val in data.items():
            if isinstance(val, Sequence) and not isinstance(val, (str, bytes, bytearray)):
                if len(val) == 0:
                    lines.append(f"{pad}{key}[0]:")
                elif all(isinstance(item, Mapping) for item in val):
                    cols: list[str] = []
                    for item in val:
                        for col in item.keys():
                            if col not in cols:
                                cols.append(col)
                    lines.append(f"{pad}{key}[{len(val)}]{{{','.join(cols)}}}:")
                    for item in val:
                        cells = [
                            _toon_scalar(item.get(col, ""), force_quote=(col == "error_msg"))
                            for col in cols
                        ]
                        lines.append(f"{pad}  {','.join(cells)}")
                else:
                    items_str = ",".join(_toon_scalar(item) for item in val)
                    lines.append(f"{pad}{key}[{len(val)}]: {items_str}")
            elif isinstance(val, Mapping):
                lines.append(f"{pad}{key}:")
                nested = to_toon(val, indent=indent + 2)
                if nested:
                    lines.append(nested)
            else:
                lines.append(f"{pad}{key}: {_toon_scalar(val)}")
        return "\n".join(lines)

    if isinstance(data, Sequence) and not isinstance(data, (str, bytes, bytearray)):
        return ",".join(_toon_scalar(item) for item in data)

    return _toon_scalar(data)


def format_errors_toon(
    errors: Sequence[Mapping[str, Any]],
    *,
    passed_files: Sequence[str] = (),
    error_key: str = "lint_errors",
    docs_hint_code: str = "RHP-lint-001",
) -> str:
    """Format passed files and diagnostic errors in TOON format for AI Healer / Critic."""
    error_rows = [
        {
            "file_path": str(err.get("file_path", "")),
            "error_code": str(err.get("error_code", "")),
            "error_msg": str(err.get("error_msg", "")),
        }
        for err in errors
    ]
    payload: dict[str, Any] = {
        "passed_files": [str(p) for p in passed_files],
        error_key: error_rows,
    }
    toon_body = to_toon(payload)
    if not error_rows:
        return toon_body

    hint_code = docs_hint_code or error_rows[0]["error_code"] or "RHP-lint-001"
    hint_line = f"for more info on errors visit respective url like {ERROR_DOCS_BASE_URL}/{hint_code}.md"
    return f"{hint_line}\n{toon_body}"
