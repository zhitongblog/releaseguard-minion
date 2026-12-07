# OpenMinion 0.1 Building Blocks Tested — ReleaseGuard Minion

> **Tested Version**: `openminion 0.1.25` (editable install from `github.com/openminion/openminion`)  
> **Environment**: Windows 11 (AMD64) · Python `3.14.7` · Local Ollama (`qwen3:8b`) + Gemini OpenAI-compatible probe (`gemini-2.5-flash`)  
> **Reproducible Probe Command**: `python scripts/run_sdk_probe.py ollama-local`  
> **Machine-Readable Evidence**: [`artifacts/sdk_probe_results.json`](artifacts/sdk_probe_results.json)

---

## Summary Matrix

| # | OpenMinion 0.1 Building Block | Tested Surface | Result | Latency / Evidence | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Agent Execution & Custom Tools** | `Agent`, `@tool(min_scope="READ_ONLY", idempotent=True)`, `forced_tools` | ✅ **PASS** | `16.60s` (`probe-tool-ollama-local-*`) | Deterministic tool execution worked reliably; `get_release_tag("openminion")` returned `openminion:v0.1.25-rc1` and grounded the final response. |
| 2 | **Typed Structured Output** | `Agent(..., output_type=BaseModel)`, `AgentOutputValidationError` | ✅ **PASS** (isolated) / ⚠️ **Rough edge** (combined with multi-tool calls) | `8.07s` (`ProbeVerdict(status='ok', score=95)`) | Works cleanly on synthesis turns; combining `output_type` with 3 custom tools in a single turn on smaller local models frequently triggers `AgentOutputValidationError` when a tool call returns an arg error. Splitting discovery (`Phase 1a`) and typed synthesis (`Phase 1b`) achieved 100% reliability. |
| 3 | **Sessions (Continuity & Isolation)** | `Agent(session_id=...)` shared vs isolated `session_id` | ⚠️ **PARTIAL** | `33.24s` (`isolated_clean=true`, `shared_recalled=false`) | Session isolation cleanly prevented cross-session bleed (`r3="UNKNOWN"`). However, across two sequential `agent.run()` calls sharing one `session_id` on `qwen3:8b`, turn 2 failed to recall `"EMERALD-77"` and drifted language—worth auditing `active_state_prompt_composition` compaction on short turns. Also discovered strict session-to-agent lock even after a failed HTTP 402 first turn (see `WHAT_WE_LEARNED.md`). |
| 4 | **Application Runtime, Streaming & Idempotency** | `APIRuntime.from_config_path`, `submit_turn()`, `handle.stream()`, `idempotency_key` | ✅ **PASS** | `5.91s` (`trace_id: 7246ed9ce8f34047a97f39804c6c42c0`) | Emitted 12 strictly monotonic `TurnChunk` events (`schema_version="openminion.turn-stream.v1"`, kinds `status` + `final_text`). Reusing the same `idempotency_key` with a conflicting payload was cleanly rejected. |
| 5 | **Bounded Delegation** | `subagent(parent, name=..., output_type=...)` | ✅ **PASS** | `8.35s` (probe) & Phase 2 live run | Cleanly spawned an isolated child session (`d5ce6d0537cb492686329b73ba3dec36`), returned typed `SecurityPeerReview` JSON, and isolated child state from the coordinator. |
| 6 | **Permissions & Human Approval Gate** | `Handoff(target=...)`, `approval_callback`, `handle.resolve_approval` | ✅ **PASS** | `7.84s` (`transfer_to_specialist:call_05bab3c3...`) | Operator `deny` callback reliably intercepted `transfer_to_specialist` *before* the specialist agent ran (`specialist_blocked=true`, response: `"Confirmation denied. The action was not run."`). |
| 7 | **Skills (Model-Facing Procedure)** | `skills/release-guard/SKILL.md` injected into agent instructions | ✅ **PASS** | Used in every `releaseguard audit` run | Clear, inspectable separation between procedural instructions (`SKILL.md`) and deterministic Python tools (`releaseguard/tools.py`). |
| 8 | **Provider Switching & Catalog** | `agents.json` (`ollama-local`, `gemini-flash`, `cortensor-portal`, `cortensor-router`), `openminion setup --list-providers --json` | ✅ **PASS** / ⚠️ **Catalog drift** | 20 providers listed | Zero code changes needed to swap providers via `--agent <id>`. Found stale recommended model ID in catalog (`gemini-3.6-flash` not present on live Gemini OpenAI-compatible endpoint; `gemini-2.5-flash` works). |
| 9 | **Diagnostics & Security Posture** | `openminion --config agents.json doctor --json` | ⚠️ **PASS with stdout pollution bug** | `ok: 23, warn: 3, fail: 0` | Rich structured security & runtime checks (26 checks total), **but** `INFO openminion.modules.tool.bootstrap` logs are emitted into stdout alongside JSON, breaking `jq` / `json.loads()` pipelines. |
| 10 | **Freshness / Grounding Guard** | Implicit runtime freshness classifier on follow-up turn | ⚠️ **False Positive Observed** | `trace_id: 937e4a288b7249eb959f610fde830af1` | A purely local session follow-up asking to *"confirm the decision from the release audit you just ran in this session"* was misclassified as a *"current regulation"* query (`Missing live-data evidence for a freshness-sensitive answer`). |

---

## Reproducing All Checks Locally

```bash
# 1. Offline deterministic unit tests (analyzer, secret redaction, bounded tools, CLI)
pytest -v

# 2. Live 6-block OpenMinion 0.1.25 SDK stress probe
python scripts/run_sdk_probe.py ollama-local

# 3. End-to-end ReleaseGuard audit on any local Git repository
releaseguard audit /path/to/your/repo --agent ollama-local

# 4. Run OpenMinion runtime diagnostics
openminion --config agents.json doctor --json
```
