"""Systematic OpenMinion 0.1.x Building-Block Probe Harness.

Exercises 7 core OpenMinion SDK building blocks against a real model and saves
machine-readable diagnostic evidence to artifacts/sdk_probe_results.json.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openminion import APIRuntime, Agent, Handoff, subagent, tool
from pydantic import BaseModel

from releaseguard.agent import (
    DEFAULT_ARTIFACTS_DIR,
    DEFAULT_CONFIG_PATH,
    configure_isolated_openminion_env,
)


class ProbeVerdict(BaseModel):
    status: str
    score: int


def run_probe(agent_id: str = "gemini-flash") -> dict[str, Any]:
    configure_isolated_openminion_env()
    results: list[dict[str, Any]] = []
    runtime = APIRuntime.from_config_path(str(DEFAULT_CONFIG_PATH))

    def record(name: str, fn) -> None:
        t0 = time.perf_counter()
        try:
            detail = fn()
            results.append(
                {
                    "block": name,
                    "status": "PASS",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                    "detail": detail,
                }
            )
            print(f"[PASS] {name} ({results[-1]['elapsed_s']}s)")
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "block": name,
                    "status": "FAIL",
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:400],
                }
            )
            print(f"[FAIL] {name}: {type(exc).__name__}: {exc}")

    try:
        # 1. Agent + @tool (READ_ONLY) + forced_tools
        def p1_tool_call() -> dict[str, Any]:
            called: list[str] = []

            @tool(min_scope="READ_ONLY", idempotent=True)
            def get_release_tag(project: str) -> str:
                """Return the active release tag for a project."""
                called.append(project)
                return f"{project}:v0.1.25-rc1"

            with Agent(
                runtime=runtime,
                agent_id=agent_id,
                instructions="Call get_release_tag and report the tag in one short sentence.",
                tools=[get_release_tag],
                forced_tools=["get_release_tag"],
                session_id=f"probe-tool-{agent_id}-{int(time.time())}",
            ) as a:
                res = a.run("What is the release tag for openminion?", timeout_seconds=180)
            return {"tool_invocations": called, "text": res.text[:200], "session_id": res.session_id}

        record("1. Agent + @tool(READ_ONLY) + forced_tools", p1_tool_call)

        # 2. Structured Pydantic Output (output_type)
        def p2_structured() -> dict[str, Any]:
            with Agent(
                runtime=runtime,
                agent_id=agent_id,
                instructions='Return JSON matching {"status": "ok", "score": 95}.',
                output_type=ProbeVerdict,
                session_id=f"probe-struct-{agent_id}-{int(time.time())}",
            ) as a:
                res = a.run("Return status='ok' and score=95.", timeout_seconds=180)
            return res.output.model_dump()

        record("2. Typed Structured Output (output_type=BaseModel)", p2_structured)

        # 3. Session Continuity vs Isolation
        def p3_sessions() -> dict[str, Any]:
            sid = f"probe-sess-{int(time.time())}"
            iso = f"probe-iso-{int(time.time())}"
            with Agent(runtime=runtime, agent_id=agent_id, session_id=sid) as a:
                r1 = a.run("Remember this deployment codename: EMERALD-77. Reply OK.", timeout_seconds=180)
                r2 = a.run("What deployment codename did I just give you?", timeout_seconds=180)
                r3 = a.run(
                    "What deployment codename did I give you? If unknown, say UNKNOWN.",
                    session_id=iso,
                    timeout_seconds=180,
                )
            recalled = "EMERALD-77" in r2.text.upper()
            isolated_ok = "EMERALD-77" not in r3.text.upper()
            return {
                "shared_recalled": recalled,
                "isolated_clean": isolated_ok,
                "r1": r1.text[:80],
                "r2": r2.text[:140],
                "r3": r3.text[:140],
            }

        record("3. Session Continuity & Isolation (session_id)", p3_sessions)

        # 4. APIRuntime.submit_turn + handle.stream() + idempotency_key conflict check
        def p4_stream_idempotency() -> dict[str, Any]:
            idem_key = f"probe-idem-{int(time.time())}"
            h1 = runtime.submit_turn(
                payload={
                    "message": "Reply with exactly: STREAM_OK",
                    "session_id": f"probe-stream-{agent_id}-{int(time.time())}",
                    "agent_id": agent_id,
                    "idempotency_key": idem_key,
                    "timeout_seconds": 180,
                    "deliver": False,
                }
            )
            kinds: list[str] = []
            seqs: list[int] = []
            for ch in h1.stream():
                kinds.append(ch.kind)
                seqs.append(int(ch.sequence))
            resp1 = h1.result(timeout_s=180)

            # Reusing same idempotency_key with a DIFFERENT message should reject cleanly
            conflict_rejected = False
            conflict_err = ""
            try:
                h2 = runtime.submit_turn(
                    payload={
                        "message": "Different payload with same idempotency key",
                        "session_id": "probe-stream",
                        "agent_id": agent_id,
                        "idempotency_key": idem_key,
                        "timeout_seconds": 30,
                        "deliver": False,
                    }
                )
                r2 = h2.result(timeout_s=30)
                conflict_rejected = bool(r2.errors)
                conflict_err = str(r2.errors)
            except Exception as exc:  # noqa: BLE001
                conflict_rejected = True
                conflict_err = f"{type(exc).__name__}: {exc}"

            return {
                "trace_id": h1.trace_id,
                "chunk_kinds": kinds,
                "monotonic_sequences": seqs == sorted(seqs),
                "final_text": resp1.final_text[:120],
                "idempotency_conflict_rejected": conflict_rejected,
                "conflict_detail": conflict_err[:160],
            }

        record("4. APIRuntime.submit_turn + stream() + idempotency_key", p4_stream_idempotency)

        # 5. Delegation: bounded subagent()
        def p5_subagent() -> dict[str, Any]:
            with Agent(runtime=runtime, name="coordinator", agent_id=agent_id) as parent:
                child = subagent(
                    parent,
                    name="reviewer",
                    instructions="Reply in one concise sentence confirming subagent review.",
                    timeout_seconds=60,
                )
                out = child.run("Review: bumped version from 0.1.0 to 0.1.1 with passing tests.")
            return {"child_text": out.text[:200], "session_id": out.session_id}

        record("5. Bounded Delegation (subagent())", p5_subagent)

        # 6. Handoff + Operator Approval Gate (deny path verified before target executes)
        def p6_handoff_approval() -> dict[str, Any]:
            approvals_seen: list[str] = []

            def deny_all(tool_name: str, args: dict[str, Any], approval_id: str) -> bool:
                approvals_seen.append(f"{tool_name}:{approval_id}")
                return False

            with Agent(
                runtime=runtime,
                name="specialist",
                agent_id=agent_id,
                instructions="Respond with SPECIALIST_RAN.",
            ) as specialist:
                with Agent(
                    runtime=runtime,
                    name="router",
                    agent_id=agent_id,
                    instructions="Always transfer to specialist.",
                    handoffs=[Handoff(target=specialist)],
                    forced_tools=["transfer_to_specialist"],
                ) as router:
                    res = router.run(
                        "Transfer this request to specialist.",
                        approval_callback=deny_all,
                        timeout_seconds=60,
                    )
            return {
                "approvals_intercepted": approvals_seen,
                "specialist_blocked": "SPECIALIST_RAN" not in res.text,
                "text": res.text[:200],
            }

        record("6. Handoff + Operator Approval Callback (deny gate)", p6_handoff_approval)

    finally:
        runtime.close()

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "agent_id": agent_id,
        "python_version": sys.version,
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r["status"] == "PASS"),
            "failed": sum(1 for r in results if r["status"] == "FAIL"),
        },
        "results": results,
    }
    DEFAULT_ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    out_file = DEFAULT_ARTIFACTS_DIR / "sdk_probe_results.json"
    out_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved probe evidence to {out_file}")
    return report


if __name__ == "__main__":
    agent = sys.argv[1] if len(sys.argv) > 1 else "gemini-flash"
    run_probe(agent)
