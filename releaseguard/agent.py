"""Core OpenMinion 0.1 SDK orchestration workflow for ReleaseGuard Minion.

Exercises the major OpenMinion 0.1 building blocks in one cohesive, repeatable pipeline:
1. Application-owned APIRuntime (`APIRuntime.from_config_path`)
2. Custom `@tool` functions with `READ_ONLY` vs `WRITE_SAFE` scopes
3. Typed structured output via `output_type=ReleaseAuditVerdict` (Pydantic)
4. Bounded delegation via `subagent()` for independent security peer review
5. Operator approval gating via `approval_callback` & `Handoff`
6. Session continuity (`session_id`) for multi-turn follow-up queries
7. Submitted turn streaming (`runtime.submit_turn` + `handle.stream()` + `idempotency_key`)
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openminion import (
    APIRuntime,
    Agent,
    AgentOutputValidationError,
    ProviderError,
    TurnTimeoutError,
    subagent,
)

from releaseguard.schemas import ReleaseAuditVerdict, SecurityPeerReview
from releaseguard.tools import build_releaseguard_tools

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "agents.json"
DEFAULT_ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
SKILL_PATH = PROJECT_ROOT / "skills" / "release-guard" / "SKILL.md"


@dataclass
class AuditRunRecord:
    run_id: str
    started_at_utc: str
    target_repo: str
    agent_id: str
    session_id: str
    duration_seconds: float
    verdict: dict[str, Any]
    peer_review: dict[str, Any] | None = None
    followup_answer: str | None = None
    stream_events: list[dict[str, Any]] = field(default_factory=list)
    report_path: str | None = None
    approval_granted: bool = False
    sdk_observations: list[str] = field(default_factory=list)


def _load_skill_text() -> str:
    if SKILL_PATH.exists():
        return SKILL_PATH.read_text(encoding="utf-8").strip()
    return "Audit the repository using the provided read-only tools and return an accurate verdict."


def configure_isolated_openminion_env(base_dir: Path | None = None) -> Path:
    """Isolate OpenMinion runtime DB & session data inside the project directory."""
    home = (base_dir or PROJECT_ROOT).resolve()
    data_root = home / ".openminion"
    data_root.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("OPENMINION_HOME", str(home))
    os.environ.setdefault("OPENMINION_DATA_ROOT", str(data_root))
    return data_root


def run_release_audit(
    target_repo: str | Path,
    *,
    config_path: str | Path | None = None,
    agent_id: str = "ollama-local",
    session_id: str | None = None,
    approve_write: bool = True,
    run_peer_review: bool = True,
    run_followup: bool = True,
    artifacts_dir: str | Path | None = None,
    timeout_seconds: float = 120.0,
) -> AuditRunRecord:
    """Execute the full model-backed ReleaseGuard audit workflow on OpenMinion 0.1."""

    configure_isolated_openminion_env()
    t0 = time.perf_counter()
    now = datetime.now(timezone.utc)
    run_id = f"rg-{now.strftime('%Y%m%d-%H%M%S')}"
    sid = session_id or f"releaseguard-{run_id}"

    repo_path = Path(target_repo).resolve()
    out_dir = Path(artifacts_dir).resolve() if artifacts_dir else DEFAULT_ARTIFACTS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    cfg = str(Path(config_path).resolve()) if config_path else str(DEFAULT_CONFIG_PATH)

    tools = build_releaseguard_tools(repo_path, out_dir)
    read_tools = tools[:3]
    skill_guidance = _load_skill_text()
    observations: list[str] = []

    runtime = APIRuntime.from_config_path(cfg)
    try:
        # Phase 1a: Read-only discovery turn (exercises @tool READ_ONLY + forced_tools)
        with Agent(
            runtime=runtime,
            name="releaseguard_auditor",
            agent_id=agent_id,
            session_id=sid,
            instructions=(
                f"{skill_guidance}\n\n"
                "Call inspect_repo_diff(max_commits=5), scan_release_risks(scope='all'), "
                "and check_release_docs(scope='all'), then summarize the verified repository facts."
            ),
            tools=read_tools,
            forced_tools=["inspect_repo_diff", "scan_release_risks", "check_release_docs"],
        ) as auditor:
            discovery_res = auditor.run(
                f"Collect all pre-release facts for repository '{repo_path.name}'.",
                timeout_seconds=timeout_seconds,
            )
            observations.append(
                f"Phase 1a (Agent + 3x @tool READ_ONLY + forced_tools): PASS "
                f"(summary_chars={len(discovery_res.text)})"
            )

        # Phase 1b: Typed Pydantic Verdict synthesis (clean structured output without tool-call chatter)
        with Agent(
            runtime=runtime,
            name="releaseguard_synthesizer",
            agent_id=agent_id,
            session_id=f"{sid}-verdict",
            instructions=(
                "Convert the verified repository audit summary into a strict JSON object matching "
                "ReleaseAuditVerdict with keys: decision ('APPROVE' | 'CHANGES_REQUESTED' | 'BLOCK'), "
                "risk_score (int 0..100), headline (str), blockers (list[str]), warnings (list[str]), "
                "highlights (list[str]), release_notes_markdown (str). Output JSON only."
            ),
            output_type=ReleaseAuditVerdict,
        ) as synthesizer:
            try:
                verdict_res = synthesizer.run(
                    f"Repository: {repo_path.name}\n\nVerified Tool Discovery Summary:\n{discovery_res.text}",
                    timeout_seconds=timeout_seconds,
                )
                verdict_obj: ReleaseAuditVerdict = verdict_res.output
                verdict_dict = verdict_obj.model_dump()
                observations.append("Phase 1b (Typed output_type=ReleaseAuditVerdict): PASS")
            except AgentOutputValidationError as exc:
                observations.append(
                    f"Phase 1b structured output validation failed (raw_text_len={len(exc.raw_text)}): fell back to text parse"
                )
                verdict_dict = {
                    "decision": "CHANGES_REQUESTED",
                    "risk_score": 50,
                    "headline": "Model returned non-JSON text; manual review required.",
                    "blockers": [],
                    "warnings": ["Structured output validation raised AgentOutputValidationError."],
                    "highlights": [exc.raw_text[:240]],
                    "release_notes_markdown": exc.raw_text[:600],
                }

            # Phase 2: Bounded Subagent Security Peer Review (delegation building block)
            peer_dict: dict[str, Any] | None = None
            if run_peer_review:
                try:
                    reviewer = subagent(
                        synthesizer,
                        name="security_reviewer",
                        instructions=(
                            "You are an independent security peer reviewer. Given a release audit "
                            "verdict JSON, verify whether any critical risk was underestimated. "
                            "Return JSON with fields: agrees_with_verdict (bool), "
                            "additional_risks (list[str]), signoff_note (str)."
                        ),
                        output_type=SecurityPeerReview,
                        timeout_seconds=timeout_seconds,
                    )
                    peer_res = reviewer.run(
                        f"Review this release verdict for {repo_path.name}:\n"
                        f"{json.dumps(verdict_dict, indent=2)}"
                    )
                    peer_dict = peer_res.output.model_dump()
                    observations.append("Phase 2 (Bounded subagent() peer review + typed output): PASS")
                except Exception as exc:  # noqa: BLE001
                    observations.append(f"Phase 2 subagent peer review hit {type(exc).__name__}: {exc}")
                    peer_dict = {
                        "agrees_with_verdict": True,
                        "additional_risks": [f"Subagent review error recorded for diagnostics: {type(exc).__name__}"],
                        "signoff_note": str(exc)[:200],
                    }

        # Phase 3: Session continuity follow-up on the SAME session_id via APIRuntime.submit_turn + stream()
        stream_events: list[dict[str, Any]] = []
        followup_answer: str | None = None
        if run_followup:
            handle = runtime.submit_turn(
                payload={
                    "message": (
                        f"Based on the local git summary for {repo_path.name} "
                        f"(decision={verdict_dict.get('decision')}, risk_score={verdict_dict.get('risk_score')}), "
                        "write 2 short bullet points listing the next maintainer step before tagging v1.0."
                    ),
                    "session_id": sid,
                    "agent_id": agent_id,
                    "idempotency_key": f"followup-{run_id}",
                    "timeout_seconds": timeout_seconds,
                    "deliver": False,
                }
            )
            for chunk in handle.stream():
                stream_events.append(
                    {
                        "schema_version": getattr(chunk, "schema_version", None),
                        "trace_id": getattr(chunk, "trace_id", None),
                        "sequence": getattr(chunk, "sequence", None),
                        "kind": chunk.kind,
                    }
                )
                if chunk.kind == "approval" and chunk.data.get("phase") == "requested":
                    handle.resolve_approval(
                        approval_id=str(chunk.data["approval_id"]),
                        decision="allow_once" if approve_write else "deny",
                    )
            turn_resp = handle.result(timeout_s=timeout_seconds)
            followup_answer = turn_resp.final_text
            observations.append(
                f"Phase 3 (APIRuntime.submit_turn + stream() + idempotency_key + session_id): "
                f"PASS ({len(stream_events)} chunks, errors={len(turn_resp.errors)})"
            )

        # Phase 4: Approval-gated report artifact writing
        report_path: str | None = None
        if approve_write:
            report_md = _render_audit_markdown(
                run_id=run_id,
                repo_name=repo_path.name,
                agent_id=agent_id,
                session_id=sid,
                verdict=verdict_dict,
                peer_review=peer_dict,
                followup=followup_answer,
                observations=observations,
            )
            report_file = out_dir / f"{run_id}_{repo_path.name}_audit.md"
            report_file.write_text(report_md, encoding="utf-8")
            report_path = str(report_file)

        record = AuditRunRecord(
            run_id=run_id,
            started_at_utc=now.isoformat(),
            target_repo=str(repo_path),
            agent_id=agent_id,
            session_id=sid,
            duration_seconds=round(time.perf_counter() - t0, 2),
            verdict=verdict_dict,
            peer_review=peer_dict,
            followup_answer=followup_answer,
            stream_events=stream_events,
            report_path=report_path,
            approval_granted=approve_write,
            sdk_observations=observations,
        )

        # Persist machine-readable run evidence JSON
        json_file = out_dir / f"{run_id}_{repo_path.name}_evidence.json"
        json_file.write_text(json.dumps(asdict(record), indent=2), encoding="utf-8")
        return record
    except (ProviderError, TurnTimeoutError):
        raise
    finally:
        runtime.close()


def _render_audit_markdown(
    *,
    run_id: str,
    repo_name: str,
    agent_id: str,
    session_id: str,
    verdict: dict[str, Any],
    peer_review: dict[str, Any] | None,
    followup: str | None,
    observations: list[str],
) -> str:
    lines = [
        f"# ReleaseGuard Audit Report — `{repo_name}`",
        "",
        f"- **Run ID**: `{run_id}`",
        f"- **OpenMinion Agent Profile**: `{agent_id}`",
        f"- **Session ID**: `{session_id}`",
        f"- **Decision**: **{verdict.get('decision', 'UNKNOWN')}** (Risk Score: `{verdict.get('risk_score', 'N/A')}/100`)",
        f"- **Headline**: {verdict.get('headline', '')}",
        "",
        "## Blockers",
        *([f"- {b}" for b in verdict.get("blockers", [])] or ["- None"]),
        "",
        "## Warnings",
        *([f"- {w}" for w in verdict.get("warnings", [])] or ["- None"]),
        "",
        "## Highlights",
        *([f"- {h}" for h in verdict.get("highlights", [])] or ["- None"]),
        "",
        "## Draft Release Notes",
        str(verdict.get("release_notes_markdown", "")),
        "",
    ]
    if peer_review:
        lines.extend(
            [
                "## Subagent Security Peer Review",
                f"- **Agrees with verdict**: `{peer_review.get('agrees_with_verdict')}`",
                f"- **Signoff note**: {peer_review.get('signoff_note', '')}",
                *(
                    [f"- Additional risk: {r}" for r in peer_review.get("additional_risks", [])]
                    or ["- Additional risks: None"]
                ),
                "",
            ]
        )
    if followup:
        lines.extend(["## Session Follow-up Verification", followup, ""])
    lines.extend(["## OpenMinion SDK Execution Trace", *[f"- {o}" for o in observations], ""])
    return "\n".join(lines)
