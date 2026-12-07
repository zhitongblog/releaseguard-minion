# 🛡️ ReleaseGuard Minion

> **An inspectable, approval-gated PR & Release Audit Agent built on the OpenMinion 0.1 Python SDK for Cortensor Hackathon #5.**

**ReleaseGuard Minion** audits any local Git repository before you tag a release or merge a PR. Powered by **OpenMinion 0.1.25**, it combines deterministic read-only repository scanners (`@tool`), typed Pydantic verdicts (`output_type`), bounded security peer review (`subagent()`), streaming `APIRuntime` turn telemetry, and operator-approved Markdown artifact generation—with zero-code provider switching across **Cortensor Portal**, **Cortensor Router**, **local Ollama**, and **OpenAI-compatible hosted models**.

---

## ✨ Why ReleaseGuard Minion?

- **Real, repeatable builder workflow**: Catches hardcoded credentials (redacted safely), missing automated tests, oversized binaries, leftover TODOs, and README/LICENSE gaps before shipping.
- **Exercises the real OpenMinion 0.1 SDK end-to-end**:
  - `APIRuntime.from_config_path("agents.json")` shared runtime lifecycle
  - Custom `@tool(min_scope="READ_ONLY")` & `@tool(min_scope="WRITE_SAFE")` with path-traversal confinement
  - `forced_tools` discovery turn + `output_type=ReleaseAuditVerdict` Pydantic synthesis
  - Bounded delegation via `subagent()` (`SecurityPeerReview`)
  - Fail-closed `Handoff` + `approval_callback` operator gating
  - Multi-turn `session_id` + `APIRuntime.submit_turn()` streaming (`openminion.turn-stream.v1`) + `idempotency_key`
  - Model-facing procedure in [`skills/release-guard/SKILL.md`](skills/release-guard/SKILL.md)
- **Thorough OpenMinion 0.1 SDK Diagnostics**: Includes an automated 6-block SDK stress probe ([`scripts/run_sdk_probe.py`](scripts/run_sdk_probe.py)) and two detailed engineering reports:
  - [`BUILDING_BLOCKS_TESTED.md`](BUILDING_BLOCKS_TESTED.md)
  - [`WHAT_WE_LEARNED.md`](WHAT_WE_LEARNED.md)

---

## 🏗️ Workflow Architecture

```text
releaseguard audit <repo> --agent <profile>
        │
        ▼
APIRuntime.from_config_path("agents.json")
        │
        ├── Phase 1a: Agent + 3x @tool(READ_ONLY) + forced_tools
        │     • inspect_repo_diff      (git branch, commits, test/source counts)
        │     • scan_release_risks     (redacted secret regex, size, TODOs, tests)
        │     • check_release_docs     (README, LICENSE, CHANGELOG, manifests)
        │
        ├── Phase 1b: Agent(output_type=ReleaseAuditVerdict)
        │     • Structured JSON verdict (APPROVE / CHANGES_REQUESTED / BLOCK, 0-100 risk)
        │
        ├── Phase 2: Bounded subagent("security_reviewer", output_type=SecurityPeerReview)
        │     • Independent peer review in isolated child session
        │
        ├── Phase 3: APIRuntime.submit_turn() + handle.stream() + idempotency_key
        │     • Captures openminion.turn-stream.v1 chunks & trace_id on shared session_id
        │
        └── Phase 4: Operator-approved report & JSON evidence saved to artifacts/
```

---

## 🚀 Quick Start

### 1. Install

```bash
git clone https://github.com/zhitongblog/releaseguard-minion.git
cd releaseguard-minion
python -m venv .venv
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
# macOS / Linux:      source .venv/bin/activate
pip install --upgrade pip
pip install -e . pytest
```

### 2. Choose Your Model Provider (`agents.json`)

| Profile (`--agent`) | Backend | Required Env / Setup |
| :--- | :--- | :--- |
| `ollama-local` *(default)* | Local Ollama (`qwen3:8b`) | `ollama serve` + `ollama pull qwen3:8b` (zero API key!) |
| `cortensor-portal` | Cortensor Portal (`https://api.cortensor.app/v1`, `oss-20b`) | `export CORTENSOR_API_KEY=...` |
| `cortensor-router` | Local Cortensor Router (`127.0.0.1:8080`) | `export CORTENSOR_API_KEY=...` |
| `gemini-flash` | Google Gemini OpenAI-compatible (`gemini-2.5-flash`) | `export GEMINI_API_KEY=...` |

### 3. Run

```bash
# Offline deterministic baseline scan (zero LLM calls)
releaseguard scan .

# Full model-backed OpenMinion 0.1 audit workflow
releaseguard audit /path/to/your/repo --agent ollama-local

# Switch to Cortensor Portal with zero code changes
releaseguard audit /path/to/your/repo --agent cortensor-portal

# Run the 6-block OpenMinion 0.1 SDK stress probe
python scripts/run_sdk_probe.py ollama-local

# Run unit tests
pytest -v
```

---

## 📊 Verified Run Evidence

- [`artifacts/sdk_probe_results.json`](artifacts/sdk_probe_results.json) — **6/6 PASS** live SDK building-block probe against `openminion 0.1.25` + `qwen3:8b`.
- [`BUILDING_BLOCKS_TESTED.md`](BUILDING_BLOCKS_TESTED.md) — Detailed breakdown of all 10 tested OpenMinion building blocks.
- [`WHAT_WE_LEARNED.md`](WHAT_WE_LEARNED.md) — 6 reproducible findings & concrete improvement suggestions (including `--json` stdout log pollution, freshness-guard false positive, and failed-turn session lock).

## 📄 License

MIT
