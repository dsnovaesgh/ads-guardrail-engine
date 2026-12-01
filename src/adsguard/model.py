"""Data contracts: an account snapshot, a proposal from any proposer, and the policy verdict."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Metrics(BaseModel):
    spend: float = 0.0
    clicks: int = 0
    leads: int = 0
    sales: int = 0  # closed sales matched back from the CRM (offline conversions)
    revenue: float = 0.0

    @property
    def cost_per_sale(self) -> float | None:
        return self.spend / self.sales if self.sales else None

    @property
    def cost_per_lead(self) -> float | None:
        return self.spend / self.leads if self.leads else None


class Entity(BaseModel):
    """A campaign (Google) or ad set (Meta): the level where budget lives."""

    id: str
    platform: Literal["google", "meta"]
    name: str
    status: Literal["active", "paused"]
    daily_budget: float
    learning: bool = False
    days_since_change: int = 30
    limited_by_budget: bool = False
    m7: Metrics = Field(default_factory=Metrics)
    m28: Metrics = Field(default_factory=Metrics)


class Account(BaseModel):
    name: str
    goal: Literal["sales"] = "sales"
    target_cost_per_sale: float
    max_daily_budget_total: float  # the client's hard monthly cap, expressed per day


class Snapshot(BaseModel):
    account: Account
    entities: list[Entity]

    def get(self, entity_id: str) -> Entity | None:
        return next((e for e in self.entities if e.id == entity_id), None)

    def total_active_budget(self) -> float:
        return sum(e.daily_budget for e in self.entities if e.status == "active")


Action = Literal["pause", "enable", "set_budget"]


class Proposal(BaseModel):
    entity_id: str
    action: Action
    new_budget: float | None = None
    rationale: str = ""


class Verdict(BaseModel):
    proposal: Proposal
    allowed: bool
    tier: Literal["auto", "human", "blocked"]
    reasons: list[str] = Field(default_factory=list)
