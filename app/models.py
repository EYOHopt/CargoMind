"""Pydantic models shared by the API, agents and engines."""
from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Mode = Literal["ocean_fcl", "ocean_lcl", "air", "rail", "road"]
Handling = Literal["standard", "refrigerated", "frozen", "fragile", "hazardous", "organic"]
Incoterm = Literal["EXW", "FCA", "FOB", "CFR", "CIF", "DAP", "DDP"]

MODE_LABELS = {
    "ocean_fcl": "Ocean (FCL)", "ocean_lcl": "Ocean (LCL)", "air": "Air", "rail": "Rail", "road": "Road",
}


class Shipment(BaseModel):
    product: str = Field(..., min_length=1, max_length=200)
    origin: str = Field(..., min_length=1, max_length=120)
    destination: str = Field(..., min_length=1, max_length=120)
    weight_kg: float = Field(..., gt=0, le=5_000_000)
    volume_cbm: Optional[float] = Field(None, gt=0, le=50_000)
    quantity: Optional[int] = Field(None, gt=0)
    goods_value_usd: Optional[float] = Field(None, ge=0)
    price_per_kg: Optional[float] = Field(None, ge=0)
    mode: Mode = "ocean_fcl"
    container: Literal["auto", "20ft", "40ft", "40hc"] = "auto"
    ship_date: date
    need_by: Optional[date] = None
    handling: Handling = "standard"
    incoterm: Incoterm = "FOB"
    locked: list[Literal["goods", "freight", "duty"]] = Field(default_factory=list)
    notes: Optional[str] = Field(None, max_length=1000)

    @field_validator("product", "origin", "destination", "notes")
    @classmethod
    def _strip(cls, v):
        return v.strip() if isinstance(v, str) else v

    @property
    def value_usd(self) -> float:
        if self.goods_value_usd:
            return float(self.goods_value_usd)
        if self.price_per_kg:
            return float(self.price_per_kg) * self.weight_kg
        return 0.0


class Source(BaseModel):
    id: int
    title: str
    url: str
    page_age: Optional[str] = None
    agent: Optional[str] = None


class Triangle(BaseModel):
    low: float
    likely: float
    high: float


class Finding(BaseModel):
    text: str
    source_ids: list[int] = Field(default_factory=list)


class RiskAssessment(BaseModel):
    """Common output of every risk/research agent."""
    category: str
    score: int                       # 0-100
    headline: str
    summary: str
    likelihood: float                # probability a material disruption hits this shipment
    delay_days: Triangle             # extra days if it hits
    cost_impact_pct: Triangle        # % increase on freight + logistics cost if it hits
    confidence: Literal["low", "medium", "high"] = "medium"
    findings: list[Finding] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    data: dict = Field(default_factory=dict)
    live: bool = False               # True if researched with live web data


class AgentRun(BaseModel):
    key: str
    name: str
    kind: Literal["claude_search", "claude", "engine"]
    status: Literal["pending", "running", "done", "error", "skipped"] = "pending"
    detail: str = ""
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    error: Optional[str] = None
    live: bool = False
