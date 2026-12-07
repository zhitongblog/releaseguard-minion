# ReleaseGuard Audit Procedure

## Purpose
Audit a local Git repository or release candidate before tagging or merging a pull request. Produce a deterministic risk assessment, flag potential secret leaks or missing tests, and only write release artifacts after explicit operator approval.

## Required Steps
1. Call `inspect_repo_diff` to inspect recent commits, branch status, and changed files.
2. Call `scan_release_risks` to detect secret-like patterns, debug leftovers, oversized files, and test-coverage gaps.
3. Call `check_release_docs` to verify README, CHANGELOG, and version manifest hygiene.
4. Synthesize findings into a concise, actionable audit verdict (`APPROVE`, `CHANGES_REQUESTED`, or `BLOCK`) with a 0–100 risk score and draft release notes.
5. Never claim a file was written unless the approval-gated `write_release_report` tool succeeded.

## Safety Rules
- Never fabricate git SHAs, file paths, or test counts not observed in tool outputs.
- Redact any detected secret-like token before repeating it in summaries.
- Always distinguish verified tool facts from recommendations.
