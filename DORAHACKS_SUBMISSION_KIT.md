# Cortensor Hackathon #5 — DoraHacks & PR Submission Kit

> **Hackathon**: Cortensor Hackathon #5 (`https://dorahacks.io/hackathon/2418/detail`)  
> **Deadline**: Dec 18, 2026 (PST) / **2026-12-19 15:59 (UTC+8)**  
> **Registration Status**: Registered (`@zhitongblog`) ✅  
> **Official Repo Starred & Forked**: `https://github.com/zhitongblog/openminion` ✅

---

## 1. Build Title & Short Tagline
- **Build Name**: `ReleaseGuard Minion`
- **Tagline**:
  > OpenMinion 0.1 Python SDK release & PR audit agent with READ_ONLY/WRITE_SAFE tools, typed Pydantic verdicts, subagent peer review, approval gates, and a 6-block SDK diagnostics harness.

---

## 2. DoraHacks Description (Copy-Paste Ready)

**ReleaseGuard Minion** is a local-first, inspectable PR & Release Audit Agent built natively on the **OpenMinion 0.1.25 Python SDK**.

### What It Does
Point `releaseguard audit <repo>` at any Git repository before tagging a release or merging a PR. Driven by a shared `APIRuntime` (`agents.json`), the agent executes a repeatable 4-phase workflow:
1. **Read-Only Discovery (`Agent` + 3× `@tool(min_scope="READ_ONLY")` + `forced_tools`)**: Inspects git commits/branch state (`inspect_repo_diff`), scans for hardcoded credentials (redacted safely), oversized files, TODOs, and test coverage (`scan_release_risks`), and checks README/LICENSE/CHANGELOG hygiene (`check_release_docs`).
2. **Typed Synthesis (`output_type=ReleaseAuditVerdict`)**: Produces a strict Pydantic verdict (`APPROVE` / `CHANGES_REQUESTED` / `BLOCK`, 0–100 risk score, blockers, warnings, highlights, and draft Markdown release notes).
3. **Bounded Delegation (`subagent()`)**: Spawns an isolated `security_reviewer` child agent returning a typed `SecurityPeerReview` signoff.
4. **Streamed Session Continuity & Approval-Gated Artifacts (`APIRuntime.submit_turn` + `handle.stream()` + `idempotency_key` + `Handoff`)**: Streams `openminion.turn-stream.v1` telemetry chunks, enforces fail-closed operator approval gating, and persists a Markdown audit report + JSON evidence bundle.

### Zero-Code Multi-Provider Support (`agents.json`)
- `ollama-local` (`qwen3:8b`, verified live with 0 external keys)
- `cortensor-portal` (`https://api.cortensor.app/v1`, `oss-20b`)
- `cortensor-router` (`http://127.0.0.1:8080/api/v2/completions`)
- `gemini-flash` (`gemini-2.5-flash` via OpenAI-compatible endpoint)

### OpenMinion 0.1 Building Blocks Tested & Actionable Feedback (25% Judging Weight)
Includes an automated 6-block SDK stress probe (`scripts/run_sdk_probe.py`, **6/6 PASS** in `artifacts/sdk_probe_results.json`) plus detailed reports in `BUILDING_BLOCKS_TESTED.md` and `WHAT_WE_LEARNED.md`, documenting **6 concrete, reproducible findings**:
1. `openminion --config agents.json doctor --json` emits 40+ `INFO` bootstrap log lines to stdout, breaking `jq` / `json.loads()` consumers.
2. Freshness-sensitive grounding guard false-positive (`"current regulation answer"`) triggered on a local session follow-up asking to confirm a local release audit.
3. Failed HTTP 402 first turn (0 completed turns) permanently locks `session_id` ownership to the failed `agent_id`, blocking provider failover on the same session.
4. Combining `output_type=BaseModel` + multiple tools on smaller local models benefits from a two-stage discovery→synthesis split (or optional SDK repair retry).
5. CLI `--config` flag is rejected when placed after subcommands (`openminion doctor --config ...`).
6. Provider catalog drift (`gemini-3.6-flash` recommended by `setup --list-providers` is not listed on Google's live OpenAI-compatible endpoint).

---

## 3. 2-Minute Demo Video Script (Quick Screen-Record Guide)
1. **0:00–0:20**: Show `README.md` & `agents.json` (highlight zero-code switching between `ollama-local` and `cortensor-portal`).
2. **0:20–0:45**: Run `pytest -v` (4/4 PASS) and `releaseguard scan ../circuitgrid-daily` (instant offline deterministic baseline).
3. **0:45–1:30**: Run `releaseguard audit ../circuitgrid-daily --agent ollama-local` — show live OpenMinion tool calls, structured `ReleaseAuditVerdict`, `subagent()` peer review, and generated Markdown report in `artifacts/`.
4. **1:30–2:15**: Show `artifacts/sdk_probe_results.json` (6/6 PASS) and walk through the top 3 concrete findings in `WHAT_WE_LEARNED.md`.

---

## 4. Bonus Opportunity: Bug Report + Fix PR to `openminion/openminion`
Our **Finding #1** (`openminion ... --json` stdout polluted by bootstrap `INFO` logs) is a clean, deterministic, 100% reproducible bug in `openminion/openminion` with a straightforward surgical fix (routing logging to `stderr` when `--json` is set). Per Hackathon #5 rules:
1. Open a concise bug report issue at `https://github.com/openminion/openminion/issues/new`.
2. Wait for team acknowledgement that the fix is in scope, then open a clean fix PR from your fork `https://github.com/zhitongblog/openminion` and link both in your submission!
