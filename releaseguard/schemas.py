"""Typed Pydantic contracts for ReleaseGuard Minion structured outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class RiskFinding(BaseModel):
    severity: Literal["critical", "high", "medium", "low"]
    category: Literal["secret", "tests", "docs", "hygiene", "size", "git"]
    file_path: str = Field(default="repository")
    summary: str
    recommendation: str


class ReleaseAuditVerdict(BaseModel):
    decision: Literal["APPROVE", "CHANGES_REQUESTED", "BLOCK"]
    risk_score: int = Field(ge=0, le=100, description="0 = zero risk, 100 = critical release blocker")
    headline: str = Field(description="One-sentence executive verdict for the maintainer")
    blockers: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    release_notes_markdown: str = Field(description="Concise Markdown release notes ready for GitHub Releases")


class SecurityPeerReview(BaseModel):
    agrees_with_verdict: bool
    additional_risks: list[str] = Field(default_factory=list)
    signoff_note: str
