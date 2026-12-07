"""Deterministic repository & release risk analyzer backing ReleaseGuard tools."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

# Conservative high-signal secret patterns (never echo raw matches!)
SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/Stripe-style API key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("GitHub personal access token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("AWS Access Key ID", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Private key block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Generic hardcoded secret assignment", re.compile(r"(?i)\b(?:api_key|auth_token|secret_key)\s*[:=]\s*['\"][A-Za-z0-9_\-]{16,}['\"]")),
]

SKIP_DIRS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    "__pycache__",
    ".openminion",
    "_upstream",
    ".wrangler",
}

TEXT_EXTENSIONS = {
    ".py",
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".json",
    ".toml",
    ".yaml",
    ".yml",
    ".md",
    ".env",
    ".sh",
    ".ps1",
    ".rs",
}


@dataclass(frozen=True)
class RepoDiffSummary:
    repo_path: str
    is_git_repo: bool
    branch: str
    head_commit: str
    recent_commits: list[str]
    working_tree_changes: list[str]
    changed_files_in_head: list[str]
    source_file_count: int
    test_file_count: int


def _run_git(repo_path: Path, args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
        return proc.returncode, proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def _iter_repo_files(repo_path: Path, max_files: int = 400) -> list[Path]:
    found: list[Path] = []
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fname in files:
            found.append(Path(root) / fname)
            if len(found) >= max_files:
                return found
    return found


def _is_test_file(rel: str) -> bool:
    low = rel.lower().replace("\\", "/")
    return (
        "/tests/" in f"/{low}"
        or "/test/" in f"/{low}"
        or low.startswith("test_")
        or ".test." in low
        or "_test." in low
        or ".spec." in low
    )


def inspect_repository(repo_path: str | Path) -> dict[str, Any]:
    root = Path(repo_path).resolve()
    if not root.exists():
        return {"error": f"Repository path does not exist: {root}"}

    rc_git, branch = _run_git(root, ["rev-parse", "--abbrev-ref", "HEAD"])
    is_git = rc_git == 0
    head_commit = ""
    recent_commits: list[str] = []
    working_changes: list[str] = []
    head_files: list[str] = []

    if is_git:
        _, head_commit = _run_git(root, ["log", "-1", "--pretty=format:%h %s (%ci)"])
        _, log_out = _run_git(root, ["log", "-n", "5", "--oneline"])
        recent_commits = [line for line in log_out.splitlines() if line.strip()]
        _, status_out = _run_git(root, ["status", "--short"])
        working_changes = [line for line in status_out.splitlines() if line.strip()][:30]
        _, diff_out = _run_git(root, ["show", "--stat", "--name-only", "--pretty=format:", "HEAD"])
        head_files = [line.strip() for line in diff_out.splitlines() if line.strip()][:40]

    files = _iter_repo_files(root)
    rel_paths = [str(p.relative_to(root)).replace("\\", "/") for p in files]
    test_files = [r for r in rel_paths if _is_test_file(r)]
    source_files = [
        r
        for r in rel_paths
        if not _is_test_file(r)
        and Path(r).suffix.lower() in {".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go"}
    ]

    summary = RepoDiffSummary(
        repo_path=str(root),
        is_git_repo=is_git,
        branch=branch if is_git else "non-git",
        head_commit=head_commit or "none",
        recent_commits=recent_commits,
        working_tree_changes=working_changes,
        changed_files_in_head=head_files,
        source_file_count=len(source_files),
        test_file_count=len(test_files),
    )
    return asdict(summary)


def scan_repository_risks(repo_path: str | Path) -> dict[str, Any]:
    root = Path(repo_path).resolve()
    if not root.exists():
        return {"error": f"Repository path does not exist: {root}"}

    findings: list[dict[str, str]] = []
    files = _iter_repo_files(root)
    todo_hits = 0
    large_files: list[str] = []

    for fpath in files:
        rel = str(fpath.relative_to(root)).replace("\\", "/")
        try:
            size = fpath.stat().st_size
        except OSError:
            continue

        if size > 1_500_000:
            large_files.append(f"{rel} ({round(size / 1_000_000, 2)} MB)")
            continue

        if fpath.suffix.lower() not in TEXT_EXTENSIONS:
            continue

        try:
            content = fpath.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        # Secret scanning (skip self-definition regex lines in analyzer.py)
        if not rel.endswith("analyzer.py"):
            for label, pattern in SECRET_PATTERNS:
                if pattern.search(content):
                    findings.append(
                        {
                            "severity": "critical",
                            "category": "secret",
                            "file_path": rel,
                            "summary": f"Potential {label} detected (redacted).",
                            "recommendation": "Remove hardcoded credential immediately and load via environment variable.",
                        }
                    )

        if not _is_test_file(rel):
            todo_hits += len(re.findall(r"\b(?:TODO|FIXME|HACK)\b", content))

    if large_files:
        findings.append(
            {
                "severity": "medium",
                "category": "size",
                "file_path": large_files[0],
                "summary": f"{len(large_files)} oversized file(s) > 1.5 MB found: {', '.join(large_files[:3])}",
                "recommendation": "Exclude build artifacts or large binaries from release commits.",
            }
        )

    if todo_hits >= 5:
        findings.append(
            {
                "severity": "low",
                "category": "hygiene",
                "file_path": "repository",
                "summary": f"{todo_hits} TODO/FIXME/HACK markers remain in non-test source files.",
                "recommendation": "Resolve or track deferred TODOs in issues before tagging a release.",
            }
        )

    test_files = [p for p in files if _is_test_file(str(p.relative_to(root)))]
    if not test_files:
        findings.append(
            {
                "severity": "high",
                "category": "tests",
                "file_path": "repository",
                "summary": "No automated test files detected in repository.",
                "recommendation": "Add at least one reproducible unit or smoke test before release.",
            }
        )

    score = 0
    for f in findings:
        if f["severity"] == "critical":
            score += 45
        elif f["severity"] == "high":
            score += 25
        elif f["severity"] == "medium":
            score += 12
        else:
            score += 5

    return {
        "repo_path": str(root),
        "files_scanned": len(files),
        "todo_markers": todo_hits,
        "computed_baseline_risk_score": min(100, score),
        "findings_count": len(findings),
        "findings": findings,
    }


def check_release_docs(repo_path: str | Path) -> dict[str, Any]:
    root = Path(repo_path).resolve()
    if not root.exists():
        return {"error": f"Repository path does not exist: {root}"}

    readme = root / "README.md"
    changelog = root / "CHANGELOG.md"
    license_file = root / "LICENSE"
    manifests = [
        name
        for name in ("pyproject.toml", "package.json", "Cargo.toml", "devvit.json")
        if (root / name).exists()
    ]

    readme_bytes = readme.stat().st_size if readme.exists() else 0
    return {
        "repo_path": str(root),
        "has_readme": readme.exists(),
        "readme_bytes": readme_bytes,
        "has_changelog": changelog.exists(),
        "has_license": license_file.exists(),
        "manifests_found": manifests,
        "hygiene_notes": [
            note
            for note in [
                "Missing README.md" if not readme.exists() else "",
                "README.md is very short (<200 bytes)" if 0 < readme_bytes < 200 else "",
                "Missing LICENSE file" if not license_file.exists() else "",
                "Missing CHANGELOG.md (optional for 0.x)" if not changelog.exists() else "",
            ]
            if note
        ],
    }
