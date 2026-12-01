"""python -m adsguard evals/scenarios/s2_leads_not_sales.json [--proposer llm|cpl_rules] [--approve]

Shows each proposal with the policy verdict, then executes: auto-tier always, human-tier only
with --approve. Writes an audit log to audit.jsonl.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from .executor import Executor, MockAdsAPI
from .llm import get_backend
from .model import Snapshot
from .policy import review
from .propose import cpl_rules, llm_propose


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("snapshot")
    ap.add_argument("--proposer", default="llm", choices=["llm", "cpl_rules"])
    ap.add_argument("--backend", default=None)
    ap.add_argument("--approve", action="store_true", help="approve human-tier proposals")
    ap.add_argument("--audit", default="audit.jsonl")
    args = ap.parse_args()

    data = json.loads(Path(args.snapshot).read_text())
    data.pop("expected", None), data.pop("note", None)
    snap = Snapshot.model_validate(data)
    props = llm_propose(snap, get_backend(args.backend))[0] if args.proposer == "llm" else cpl_rules(snap)

    ex = Executor(MockAdsAPI(snap), audit_path=Path(args.audit))
    for p in props:
        v = review(p, snap)
        value = f" -> R$ {p.new_budget:g}/day" if p.new_budget else ""
        print(f"[{v.tier.upper():7}] {p.entity_id}: {p.action}{value}")
        print(f"          why: {p.rationale}")
        if v.reasons:
            print(f"          policy: {'; '.join(v.reasons)}")
        r = ex.apply(p, approved_by="cli" if args.approve else None)
        print(f"          result: {r['result']}\n")
    if not props:
        print("No changes proposed.")


if __name__ == "__main__":
    main()
