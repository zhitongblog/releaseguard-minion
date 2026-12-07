# What We Learned — Actionable Feedback for OpenMinion 0.1 & Cortensor Builders

Building and stress-testing **ReleaseGuard Minion** on **`openminion 0.1.25`** (Windows 11 + Python 3.14.7 + real Ollama & Gemini providers) showed that the core architecture—shared `APIRuntime`, typed `@tool` scopes, `subagent()` isolation, and fail-closed `Handoff` approvals—is already remarkably well thought out.

Below are **6 concrete, reproducible rough edges and actionable product improvements** we encountered during real execution, ordered by builder impact.

---

## 1. `--json` CLI Output Polluted by Bootstrap `INFO` Logs (Reproducible Bug)

- **Steps to reproduce**:
  ```bash
  openminion --config agents.json doctor --json | python -c "import sys, json; json.load(sys.stdin)"
  ```
- **Expected**: Valid machine-readable JSON on `stdout`, with all diagnostic/bootstrap logs routed to `stderr`.
- **Actual**: Over 40 lines of `INFO openminion.modules.tool.bootstrap: ... registered via REGISTRAR` are emitted before the JSON payload, causing JSON parsers (`jq`, `json.loads`) to fail. Similarly, when `agents.json` is missing, `openminion doctor --json` prints plain text (`openminion: config file not found: ...`) instead of a structured JSON error envelope.
- **Suggested fix**: Route all Python `logging` handlers to `sys.stderr` (or elevate log level to `WARNING` whenever `--json` is active) and return `{"ok": false, "error": "config_not_found", ...}` on fatal CLI pre-checks under `--json`.

---

## 2. Freshness Grounding Guard False-Positive Overrides `output_type=BaseModel` JSON (Root Cause Located)

- **Observed in live runs** (`trace_id: 937e4a288b7249eb959f610fde830af1` and `artifacts/rg-20261207-133139_circuitgrid-daily_evidence.json`):
  - Prompt: Local repository synthesis / session follow-up containing git dates and words like `"audit"` / `"regulation"` / `"decision"`, **including turns with `output_type=ReleaseAuditVerdict` and `output_type=SecurityPeerReview`**.
  - Actual OpenMinion response:
    > `ollama-local: I couldn't provide a grounded current regulation answer because Missing live-data evidence for a freshness-sensitive answer.; Missing exact-date evidence for an exact-date freshness answer..`
  - **Source-level root cause**: In `src/openminion/modules/brain/runtime/verification/policy.py:271-315` (`verify_freshness_answer` & `build_freshness_failure_message`), when the heuristic freshness classifier marks a local prompt as `time_sensitive` + `require_live_data`, any pure synthesis turn (where `action_result` is `None` because verified tool outputs were passed in from a previous turn or session) fails `_has_structured_evidence(action_result)` and **overwrites the model's valid JSON output with a prose refusal string**, causing `AgentOutputValidationError` (`Invalid JSON: expected value at line 1 column 1`).
- **Suggested fix**:
  1. Do not classify local repository/code/git synthesis prompts as `current regulation` web-freshness queries.
  2. Never overwrite an `output_type`-constrained turn with an unstructured prose refusal string without raising a typed `FreshnessVerificationError` or allowing a per-agent/per-turn opt-out (`grounding_policy="local_workspace"`).

---

## 3. Failed First Turn Permanently Locks `session_id` to the Failed `agent_id` — [Reported as #1031](https://github.com/openminion/openminion/issues/1031)

- **Steps to reproduce**:
  1. Run `Agent(agent_id="gemini-flash", session_id="probe-tool-call").run(...)` when `gemini-flash` fails with HTTP `402 Payment Required` (0 completed turns).
  2. Retry the exact same `session_id="probe-tool-call"` with fallback profile `agent_id="ollama-local"`.
- **Expected**: Either a failed zero-turn session is not locked, or `APIRuntime` allows provider-fallback handoff on the same `session_id`.
- **Actual**: `TurnRequestError: Session 'probe-tool-call' belongs to agent 'gemini-flash', not 'ollama-local'; use a new session_id for 'ollama-local'.`
- **Suggested fix**: Only commit `session -> agent_id` ownership after at least one turn succeeds (or support explicit `allow_agent_switch=True` for multi-provider failover workflows like Cortensor Portal → local Ollama fallback).

---

## 4. Combining `output_type=BaseModel` + Multiple `@tool` Calls on Local Models

- **Observation**: When a single `Agent` turn combines 3 `@tool` functions *and* `output_type=ReleaseAuditVerdict` on a local 8B model (`qwen3:8b`), any minor tool argument hallucination (e.g. passing an undeclared `file_patterns` arg to a zero-arg `@tool`) causes the model to respond with prose explaining the tool error, immediately raising `AgentOutputValidationError`.
- **Workaround that worked 100%**: Split the workflow into two clean OpenMinion stages—`Phase 1a` (tool discovery with `forced_tools` + single explicit default arg on every `@tool`) and `Phase 1b` (pure structured synthesis with `output_type=ReleaseAuditVerdict`).
- **Suggested SDK improvement**: Add an optional `structured_output_repair_attempts=1` retry loop in `Agent.run()` and strip the `f"{agent_id}: "` display prefix before JSON parsing when `output_type` is active.

---

## 5. Subcommand Flag Placement Friction (`--config` Only Accepted Before Subcommand)

- **Steps to reproduce**: `openminion doctor --config agents.json --json` fails with `unrecognized arguments: --config`, whereas `openminion --config agents.json doctor --json` succeeds.
- **Suggested fix**: Register `--config`, `--home-root`, and `--data-root` on shared parent parsers for subcommands (`doctor`, `run`, `tools`, `agent`) so both positions work naturally.

---

## 6. Provider Catalog Recommended Model Drift — [Reported as #1032](https://github.com/openminion/openminion/issues/1032)

- **Observation**: `openminion setup --list-providers --json` recommends `gemini-3.6-flash` for the `gemini` provider, which is not available on Google's live OpenAI-compatible `/v1beta/openai/models` catalog (`gemini-2.5-flash`, `gemini-2.5-flash-lite`, and `gemini-3-flash-preview` are available).
- **Suggested fix**: Periodically validate `recommended_models` in CI or mark catalog defaults as hints with an interactive model-list fetch during `openminion setup`.

---

## What Worked Especially Well

- **Fail-closed `Handoff` approvals**: Our `deny_all` `approval_callback` intercepted `transfer_to_specialist` cleanly *before* the target agent executed—ideal for production release and ops workflows.
- **Typed `APIRuntime.submit_turn()` streaming**: The `openminion.turn-stream.v1` chunk sequence contract (`trace_id` + monotonic `sequence` + terminal `status`) is clean, predictable, and easy to persist as audit evidence.
- **Provider-agnostic `agents.json` profiles**: Switching between local Ollama, Gemini, and **Cortensor Portal (`https://api.cortensor.app/v1`)** required zero Python code changes.
