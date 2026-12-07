"""Rich CLI entrypoint for ReleaseGuard Minion."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from releaseguard.agent import DEFAULT_CONFIG_PATH, run_release_audit
from releaseguard.analyzer import check_release_docs, inspect_repository, scan_repository_risks

console = Console()


def cmd_scan(args: argparse.Namespace) -> int:
    """Offline deterministic scan (zero LLM calls) to inspect repository baseline."""
    repo = Path(args.repo).resolve()
    payload = {
        "diff": inspect_repository(repo),
        "risks": scan_repository_risks(repo),
        "docs": check_release_docs(repo),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    table = Table(title=f"ReleaseGuard Deterministic Baseline — {repo.name}")
    table.add_column("Check", style="cyan")
    table.add_column("Result", style="white")
    table.add_row("Branch", str(payload["diff"].get("branch")))
    table.add_row("HEAD", str(payload["diff"].get("head_commit")))
    table.add_row("Source / Test files", f"{payload['diff'].get('source_file_count')} / {payload['diff'].get('test_file_count')}")
    table.add_row("Baseline risk score", f"{payload['risks'].get('computed_baseline_risk_score')}/100")
    table.add_row("Findings", str(payload["risks"].get("findings_count")))
    table.add_row("Manifests", ", ".join(payload["docs"].get("manifests_found", [])) or "none")
    console.print(table)
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    """Run the full model-backed OpenMinion 0.1 ReleaseGuard audit pipeline."""
    repo = Path(args.repo).resolve()
    console.print(
        Panel.fit(
            f"[bold green]ReleaseGuard Minion[/bold green]\n"
            f"Target: [cyan]{repo}[/cyan]\n"
            f"Agent Profile: [yellow]{args.agent}[/yellow]\n"
            f"Config: {args.config}",
            title="OpenMinion 0.1 SDK Run",
        )
    )

    record = run_release_audit(
        repo,
        config_path=args.config,
        agent_id=args.agent,
        session_id=args.session,
        approve_write=not args.no_write,
        run_peer_review=not args.skip_peer_review,
        run_followup=not args.skip_followup,
        timeout_seconds=args.timeout,
    )

    verdict = record.verdict
    color = {"APPROVE": "green", "CHANGES_REQUESTED": "yellow", "BLOCK": "red"}.get(
        str(verdict.get("decision")), "white"
    )
    console.print(
        Panel(
            f"[bold {color}]Decision: {verdict.get('decision')} "
            f"(Risk {verdict.get('risk_score')}/100)[/bold {color}]\n"
            f"{verdict.get('headline')}\n\n"
            f"Duration: {record.duration_seconds}s | Session: {record.session_id}\n"
            f"Report: {record.report_path or 'not written'}",
            title="Release Audit Verdict",
        )
    )
    if record.followup_answer:
        console.print(Panel(record.followup_answer, title="Session Continuity Follow-up"))
    for obs in record.sdk_observations:
        console.print(f"  [dim]• {obs}[/dim]")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="releaseguard",
        description="ReleaseGuard Minion — OpenMinion 0.1 SDK PR & Release Audit Agent",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Run offline deterministic repository risk scan")
    p_scan.add_argument("repo", nargs="?", default=".", help="Path to target repository")
    p_scan.add_argument("--json", action="store_true", help="Output raw JSON")
    p_scan.set_defaults(func=cmd_scan)

    p_audit = sub.add_parser("audit", help="Run full model-backed OpenMinion 0.1 audit workflow")
    p_audit.add_argument("repo", nargs="?", default=".", help="Path to target repository")
    p_audit.add_argument("--config", default=str(DEFAULT_CONFIG_PATH), help="Path to agents.json")
    p_audit.add_argument("--agent", default="ollama-local", help="Agent profile id from agents.json")
    p_audit.add_argument("--session", default=None, help="Explicit session_id for continuity")
    p_audit.add_argument("--timeout", type=float, default=120.0)
    p_audit.add_argument("--no-write", action="store_true", help="Skip writing Markdown artifact")
    p_audit.add_argument("--skip-peer-review", action="store_true", help="Skip subagent peer review")
    p_audit.add_argument("--skip-followup", action="store_true", help="Skip APIRuntime stream follow-up")
    p_audit.set_defaults(func=cmd_audit)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
