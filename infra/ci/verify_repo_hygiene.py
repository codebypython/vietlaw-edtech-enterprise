"""Cross-platform Repository Hygiene, AST, Anti-Emoji, Zero-SQLite & LF Shell Verifier.

Runs identically on Linux GitHub Actions runners and Windows developer workstations.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

IGNORE_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        "dist",
        "build",
        "playwright-report",
        "test-results",
        "backups",
    }
)

EMOJI_SCAN_ROOTS = (
    "backend",
    "frontend/src",
    "frontend/e2e",
    "frontend/scripts",
    "frontend/nginx.conf",
    "docs",
    "infra",
    ".github",
    "docker-compose.yml",
    "PROGRESS.md",
    "DESIGN.md",
    "README.md",
)

EMOJI_TEXT_EXTS = frozenset(
    {
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".mjs",
        ".cjs",
        ".css",
        ".html",
        ".json",
        ".md",
        ".yml",
        ".yaml",
        ".sh",
        ".ps1",
        ".sql",
        ".conf",
    }
)

EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001f9ff"
    "\U0001fa00-\U0001faff"
    "\u2600-\u26ff"
    "\u2700-\u27bf"
    "]"
)

SQLITE_RUNTIME_RE = re.compile(r"\b(?:sqlite3|aiosqlite)\b|\.sqlite(?:3)?\b", flags=re.IGNORECASE)


def _walk_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORE_DIRS)
        for fname in sorted(filenames):
            found.append(Path(dirpath) / fname)
    return found


def _load_yaml_module() -> Any | None:
    try:
        import yaml  # type: ignore[import-untyped]

        return yaml
    except ImportError:
        return None


def _basic_yaml_check(content: str) -> str | None:
    for line_no, raw_line in enumerate(content.splitlines(), 1):
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if "\t" in raw_line[:indent]:
            return f"Line {line_no}: tab indentation is forbidden in YAML"
    return None


def verify_repository(repo_root: Path) -> tuple[bool, list[str], dict[str, int]]:
    failures: list[str] = []
    counts = {
        "py_ast_checked": 0,
        "json_checked": 0,
        "yaml_checked": 0,
        "sh_lf_checked": 0,
        "emoji_files_scanned": 0,
        "backend_app_sqlite_scanned": 0,
    }
    yaml_mod = _load_yaml_module()

    all_files = _walk_files(repo_root)
    for path in all_files:
        rel = path.relative_to(repo_root).as_posix()
        suffix = path.suffix.lower()

        if suffix in {".db", ".sqlite", ".sqlite3"}:
            failures.append(f"[SQLITE_ARTIFACT_FORBIDDEN] Database artifact present: {rel}")
            continue

        if suffix == ".py":
            counts["py_ast_checked"] += 1
            try:
                source = path.read_text(encoding="utf-8")
                ast.parse(source, filename=rel)
            except (UnicodeDecodeError, SyntaxError) as exc:
                failures.append(f"[PYTHON_AST_FAIL] {rel}: {exc}")
                continue

            if rel.startswith("backend/app/"):
                counts["backend_app_sqlite_scanned"] += 1
                if SQLITE_RUNTIME_RE.search(source):
                    failures.append(
                        f"[SQLITE_IMPORT_FORBIDDEN] Forbidden SQLite reference in {rel}"
                    )

        elif suffix == ".json":
            counts["json_checked"] += 1
            try:
                raw_json = path.read_text(encoding="utf-8")
                if raw_json.strip():
                    json.loads(raw_json)
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                failures.append(f"[JSON_SYNTAX_FAIL] {rel}: {exc}")

        elif suffix in {".yml", ".yaml"}:
            counts["yaml_checked"] += 1
            try:
                raw_yaml = path.read_text(encoding="utf-8")
                if raw_yaml.strip():
                    if yaml_mod is not None:
                        yaml_mod.safe_load(raw_yaml)
                    else:
                        err = _basic_yaml_check(raw_yaml)
                        if err:
                            failures.append(f"[YAML_SYNTAX_FAIL] {rel}: {err}")
            except Exception as exc:
                failures.append(f"[YAML_SYNTAX_FAIL] {rel}: {exc}")

        elif suffix == ".sh":
            counts["sh_lf_checked"] += 1
            raw_bytes = path.read_bytes()
            if b"\r\n" in raw_bytes or b"\r" in raw_bytes:
                failures.append(f"[SHELL_CRLF_FORBIDDEN] {rel} contains CR/CRLF bytes")

    # Targeted anti-emoji scan across source, infra, CI, and documentation
    for target_rel in EMOJI_SCAN_ROOTS:
        target = repo_root / target_rel
        if not target.exists():
            continue
        scan_list = [target] if target.is_file() else _walk_files(target)
        for path in scan_list:
            if path.suffix.lower() not in EMOJI_TEXT_EXTS:
                continue
            rel = path.relative_to(repo_root).as_posix()
            if rel.startswith(".env"):
                continue
            counts["emoji_files_scanned"] += 1
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError as exc:
                failures.append(f"[UTF8_DECODE_FAIL] {rel}: {exc}")
                continue
            match = EMOJI_RE.search(text)
            if match:
                cp = f"U+{ord(match.group(0)):04X}"
                failures.append(f"[EMOJI_FORBIDDEN] Found decorative symbol {cp} in {rel}")

    return len(failures) == 0, failures, counts


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    repo_root = Path(__file__).resolve().parents[2]
    ok, failures, counts = verify_repository(repo_root)
    if not ok:
        print(f"[HYGIENE_FAIL] Detected {len(failures)} violation(s):", file=sys.stderr)
        for item in failures:
            print(f" - {item}", file=sys.stderr)
        return 1

    print(
        "[HYGIENE_PASS] "
        f"py_ast={counts['py_ast_checked']}, "
        f"json={counts['json_checked']}, "
        f"yaml={counts['yaml_checked']}, "
        f"sh_lf={counts['sh_lf_checked']}, "
        f"emoji_scanned={counts['emoji_files_scanned']}, "
        f"sqlite_checked={counts['backend_app_sqlite_scanned']} (0 violations)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
