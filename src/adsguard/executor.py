"""Deterministic execution against an ads API, with an audit trail.

The executor is the only code that writes to the platform. It re-runs the policy on the
CURRENT state before every change (two approved proposals can break the cap together),
records before/after for rollback, and is idempotent per proposal.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from .model import Proposal, Snapshot, Verdict
from .policy import Limits, review


class MockAdsAPI:
    """Stands in for the Google Ads / Meta Marketing APIs: holds state, applies mutations."""

    def __init__(self, snap: Snapshot):
        self.snap = snap.model_copy(deep=True)
        self.calls: list[dict] = []

    def mutate(self, p: Proposal) -> dict:
        e = self.snap.get(p.entity_id)
        before = {"status": e.status, "daily_budget": e.daily_budget}
        if p.action == "pause":
            e.status = "paused"
        elif p.action == "enable":
            e.status = "active"
        elif p.action == "set_budget":
            e.daily_budget = float(p.new_budget)
        e.days_since_change = 0
        after = {"status": e.status, "daily_budget": e.daily_budget}
        self.calls.append({"entity_id": e.id, "before": before, "after": after})
        return {"before": before, "after": after}


def proposal_key(p: Proposal) -> str:
    raw = f"{p.entity_id}|{p.action}|{p.new_budget}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass
class Executor:
    api: MockAdsAPI
    limits: Limits = field(default_factory=Limits)
    audit_path: Path | None = None
    dry_run: bool = False
    done: set[str] = field(default_factory=set)

    def _log(self, record: dict) -> None:
        record["at"] = datetime.now(UTC).isoformat(timespec="seconds")
        if self.audit_path:
            with self.audit_path.open("a") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def apply(self, p: Proposal, approved_by: str | None) -> dict:
        key = proposal_key(p)
        if key in self.done:
            return {"key": key, "result": "skipped_duplicate"}
        v: Verdict = review(p, self.api.snap, self.limits)  # re-check against live state
        if not v.allowed:
            rec = {"key": key, "result": "blocked_at_execution", "reasons": v.reasons, **p.model_dump()}
        elif v.tier == "human" and not approved_by:
            rec = {"key": key, "result": "needs_approval", **p.model_dump()}
        elif self.dry_run:
            rec = {"key": key, "result": "dry_run", "tier": v.tier, **p.model_dump()}
        else:
            change = self.api.mutate(p)
            self.done.add(key)
            rec = {"key": key, "result": "applied", "tier": v.tier, "approved_by": approved_by or "auto",
                   **change, **p.model_dump()}
        self._log(rec)
        return rec
