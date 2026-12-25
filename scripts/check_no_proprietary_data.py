"""Zero-leak guard script for the DraftReserve public repo.

Scans `git ls-files` and fails non-zero if any of the following are detected:
  1. Forbidden extensions (.zst, .jsonl, .parquet, .duckdb, .sqlite)
  2. Forbidden data paths (grid-data/, data/raw/, data/cache/)
  3. Tracked file larger than 2 MB
  4. Proprietary GRID event payload markers in non-script / non-test text files
     ("seriesStateDelta", "includesFullState", "correlationId", events_.*_grid\\.jsonl)
  5. Any `.json` file under `fixtures/` missing top-level `"synthetic": true`
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_EXTENSIONS = {".zst", ".jsonl", ".parquet", ".duckdb", ".sqlite"}
FORBIDDEN_PATH_PREFIXES = ("grid-data/", "data/raw/", "data/cache/")
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024  # 2 MB

TEXT_SCAN_EXTENSIONS = {".json", ".csv", ".tsv", ".md", ".txt", ".yaml", ".yml", ".toml", ".cfg", ".ini"}
EXEMPT_CONTENT_SCAN_PREFIXES = ("scripts/", "tests/", "src/")
EXEMPT_CONTENT_SCAN_FILES = {"README.md"}

PROPRIETARY_CONTENT_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("seriesStateDelta", re.compile(r'"seriesStateDelta"')),
    ("includesFullState", re.compile(r'"includesFullState"')),
    ("correlationId", re.compile(r'"correlationId"')),
    ("events_*_grid.jsonl", re.compile(r"events_[A-Za-z0-9_-]+_grid\.jsonl")),
]


def run_git_ls_files(repo_root: Path | None = None) -> list[str]:
    """Return list of tracked file paths (relative to repo root)."""
    result = subprocess.run(
        ["git", "ls-files"],
        capture_output=True,
        text=True,
        check=True,
        cwd=repo_root,
    )
    return [line.replace("\\", "/") for line in result.stdout.splitlines() if line.strip()]


def is_content_scan_exempt(rel_path: str) -> bool:
    """Return True for code/test/script files or the README that document markers."""
    normalized = rel_path.replace("\\", "/")
    if normalized in EXEMPT_CONTENT_SCAN_FILES:
        return True
    if normalized.startswith(EXEMPT_CONTENT_SCAN_PREFIXES):
        return True
    # Only skip Python source code when scanning for markers
    return Path(normalized).suffix.lower() == ".py"


def scan_file_content(rel_path: str, content: str) -> list[str]:
    """Inspect a file's text content for proprietary markers and fixture metadata."""
    errors: list[str] = []
    normalized = rel_path.replace("\\", "/")
    suffix = Path(normalized).suffix.lower()

    if not is_content_scan_exempt(normalized) and (
        suffix in TEXT_SCAN_EXTENSIONS or normalized.startswith("fixtures/")
    ):
        for label, pattern in PROPRIETARY_CONTENT_PATTERNS:
            if pattern.search(content):
                errors.append(f"PROPRIETARY MARKER '{label}': {normalized}")

    if normalized.startswith("fixtures/") and suffix == ".json":
        try:
            payload = json.loads(content)
        except json.JSONDecodeError as exc:
            errors.append(f"INVALID FIXTURE JSON: {normalized} ({exc})")
        else:
            if not isinstance(payload, dict) or payload.get("synthetic") is not True:
                errors.append(f"FIXTURE MISSING '\"synthetic\": true': {normalized}")

    return errors


def check_paths(tracked: list[str], repo_root: Path | None = None) -> list[str]:
    """Run all zero-leak checks against an explicit list of repo-relative paths."""
    root = repo_root or Path(".")
    errors: list[str] = []

    for raw_path in tracked:
        rel_path = raw_path.replace("\\", "/")
        path = root / rel_path

        # 1. Forbidden extensions
        if path.suffix.lower() in FORBIDDEN_EXTENSIONS:
            errors.append(f"FORBIDDEN EXTENSION: {rel_path}")

        # 2. Forbidden path prefixes
        for prefix in FORBIDDEN_PATH_PREFIXES:
            if rel_path.startswith(prefix):
                errors.append(f"FORBIDDEN PATH: {rel_path} (matches '{prefix}')")
                break

        # 3. Large binary (>2 MB)
        try:
            is_file = path.is_file()
            size = path.stat().st_size if is_file else 0
        except OSError:
            continue

        if is_file and size > MAX_FILE_SIZE_BYTES:
            errors.append(f"LARGE FILE (>2 MB): {rel_path}")

        # 4. Content-level scan for text/JSON/CSV/fixtures
        if is_file and (
            path.suffix.lower() in TEXT_SCAN_EXTENSIONS or rel_path.startswith("fixtures/")
        ):
            try:
                content = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            errors.extend(scan_file_content(rel_path, content))

    return errors


def check(repo_root: Path | None = None) -> list[str]:
    """Run all zero-leak checks against `git ls-files`."""
    tracked = run_git_ls_files(repo_root=repo_root)
    return check_paths(tracked, repo_root=repo_root)


def main() -> int:
    errors = check()
    if errors:
        print(
            "ZERO-LEAK GUARD FAILED — proprietary data detected in tracked files:",
            file=sys.stderr,
        )
        for err in errors:
            print(f"  {err}", file=sys.stderr)
        print(
            f"\n{len(errors)} issue(s) found. Remove these files from tracking and retry.",
            file=sys.stderr,
        )
        return 1

    print("ZERO-LEAK GUARD PASSED — no proprietary data tracked in the repo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
