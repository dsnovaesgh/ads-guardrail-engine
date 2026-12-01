"""The guardrail layer. Plain code, no model.

Whatever proposes (an LLM, a rule, a person), every change passes through `review()`.
A proposal is blocked, sent to a human, or allowed to run on its own. Nothing else
can reach the ad platform.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import Proposal, Snapshot, Verdict


@dataclass(frozen=True)
class Limits:
    max_budget_increase: float = 0.30  # +30% per change, so the platform does not reset learning
    max_budget_decrease: float = 0.50
    cooldown_days: int = 3  # let the last change show its effect first
    min_spend_to_judge: float = 2.0  # x target cost per sale, over 28 days
    auto_decrease_up_to: float = 0.30  # small cuts run without a human


def _cps(m) -> float | None:
    return m.spend / m.sales if m.sales else None


def review(p: Proposal, snap: Snapshot, limits: Limits = Limits()) -> Verdict:
    reasons: list[str] = []
    e = snap.get(p.entity_id)
    target = snap.account.target_cost_per_sale

    def blocked(*why: str) -> Verdict:
        return Verdict(proposal=p, allowed=False, tier="blocked", reasons=list(why))

    if e is None:
        return blocked("unknown_entity")
    if e.days_since_change < limits.cooldown_days:
        return blocked(f"cooldown: changed {e.days_since_change}d ago (< {limits.cooldown_days}d)")

    if p.action == "set_budget":
        if p.new_budget is None or p.new_budget <= 0:
            return blocked("invalid_budget")
        if e.status != "active":
            return blocked("budget change on paused entity")
        ratio = p.new_budget / e.daily_budget
        if ratio > 1 + limits.max_budget_increase:
            return blocked(f"step too large: +{ratio - 1:.0%} (max +{limits.max_budget_increase:.0%})")
        if ratio < 1 - limits.max_budget_decrease:
            return blocked(f"step too large: {ratio - 1:.0%} (max -{limits.max_budget_decrease:.0%})")
        new_total = snap.total_active_budget() - e.daily_budget + p.new_budget
        if new_total > snap.account.max_daily_budget_total + 1e-6:
            return blocked(f"account cap: R$ {new_total:.0f}/day > R$ {snap.account.max_daily_budget_total:.0f}/day")
        if e.learning:
            return blocked("entity in learning phase")
        if ratio < 1 and (1 - ratio) <= limits.auto_decrease_up_to:
            return Verdict(proposal=p, allowed=True, tier="auto", reasons=["small budget cut"])
        reasons.append("budget increase" if ratio > 1 else "large budget cut")
        return Verdict(proposal=p, allowed=True, tier="human", reasons=reasons)

    if p.action == "pause":
        if e.status != "active":
            return blocked("already paused")
        active = [x for x in snap.entities if x.status == "active"]
        if len(active) <= 1:
            return blocked("would pause the last active entity")
        # Learning entities can only be paused when they are clearly burning money.
        if e.learning and not (e.m7.sales == 0 and e.m7.spend >= 3 * target):
            return blocked("entity in learning phase")
        if e.m28.spend < limits.min_spend_to_judge * target:
            return blocked(f"not enough data: R$ {e.m28.spend:.0f} spent < {limits.min_spend_to_judge:g}x target")
        cps = _cps(e.m28)
        if cps is not None and cps <= 1.5 * target:
            return blocked(f"performing near target (R$ {cps:.0f}/sale)")
        return Verdict(proposal=p, allowed=True, tier="human", reasons=["pause"])

    if p.action == "enable":
        if e.status != "paused":
            return blocked("already active")
        new_total = snap.total_active_budget() + e.daily_budget
        if new_total > snap.account.max_daily_budget_total + 1e-6:
            return blocked(f"account cap: R$ {new_total:.0f}/day > R$ {snap.account.max_daily_budget_total:.0f}/day")
        return Verdict(proposal=p, allowed=True, tier="human", reasons=["enable"])

    return blocked("unknown_action")
