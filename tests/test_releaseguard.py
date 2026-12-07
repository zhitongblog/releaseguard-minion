"""Unit tests for ReleaseGuard Minion deterministic engine, schemas, and OpenMinion tool contracts."""

from __future__ import annotations

import json
from pathlib import Path

from releaseguard.analyzer import check_release_docs, inspect_repository, scan_repository_risks
from releaseguard.cli import build_parser, cmd_scan
from releaseguard.schemas import ReleaseAuditVerdict, SecurityPeerReview
from releaseguard.tools import build_releaseguard_tools


def test_secret_scanner_detects_and_redacts_credentials(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Demo Repo\n" + "x" * 250, encoding="utf-8")
    (tmp_path / "app.py").write_text(
        'TOKEN = "ghp_1234567890abcdefghij1234567890abcd"\n',
        encoding="utf-8",
    )
    risks = scan_repository_risks(tmp_path)
    assert risks["findings_count"] >= 2  # secret + missing tests
    secret_findings = [f for f in risks["findings"] if f["category"] == "secret"]
    assert len(secret_findings) == 1
    assert secret_findings[0]["severity"] == "critical"
    assert "ghp_123456" not in json.dumps(risks)  # never leaks raw secret


def test_clean_repo_scores_zero_risk(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Clean Repo\n" + "Documentation line.\n" * 20, encoding="utf-8")
    (tmp_path / "LICENSE").write_text("MIT License", encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text("# Changelog\n## 0.1.0\n", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname="demo"\n', encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ok.py").write_text("def test_ok(): assert True\n", encoding="utf-8")

    risks = scan_repository_risks(tmp_path)
    docs = check_release_docs(tmp_path)
    diff = inspect_repository(tmp_path)

    assert risks["computed_baseline_risk_score"] == 0
    assert docs["has_readme"] and docs["has_license"] and docs["has_changelog"]
    assert "pyproject.toml" in docs["manifests_found"]
    assert diff["test_file_count"] == 1


def test_openminion_tools_and_bounded_write(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    artifacts = tmp_path / "artifacts"
    repo.mkdir()
    (repo / "README.md").write_text("# Sample\n", encoding="utf-8")

    tools = build_releaseguard_tools(repo, artifacts)
    assert len(tools) == 4
    write_tool = tools[3]
    # Attempt path traversal in filename -> must be confined to artifacts dir
    out = json.loads(write_tool(filename="../../escape.md", markdown_body="# Safe Report"))
    assert out["written"] is True
    assert Path(out["path"]).parent == artifacts.resolve()
    assert (artifacts / "escape.md").exists()


def test_pydantic_schemas_and_cli_scan(tmp_path: Path, capsys) -> None:
    verdict = ReleaseAuditVerdict(
        decision="APPROVE",
        risk_score=10,
        headline="Clean release ready to ship.",
        highlights=["All tests passing"],
        release_notes_markdown="## v0.1.0\n- Initial release",
    )
    assert verdict.decision == "APPROVE"
    peer = SecurityPeerReview(agrees_with_verdict=True, signoff_note="Verified.")
    assert peer.agrees_with_verdict is True

    (tmp_path / "README.md").write_text("# CLI Test\n", encoding="utf-8")
    parser = build_parser()
    args = parser.parse_args(["scan", str(tmp_path), "--json"])
    rc = cmd_scan(args)
    assert rc == 0
    parsed = json.loads(capsys.readouterr().out)
    assert "diff" in parsed and "risks" in parsed and "docs" in parsed
