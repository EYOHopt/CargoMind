"""Agent framework: shared context, base class, common LLM output schema."""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Awaitable, Callable, Literal, Optional

from pydantic import BaseModel, Field

from ..llm import Claude, SourceBook, Usage
from ..models import MODE_LABELS, Finding, RiskAssessment, Shipment, Triangle
from ..reference import geo
from ..reference.routing import Place, Route

log = logging.getLogger("cargomind.agents")

SYSTEM_BASE = (
    "You are a specialist agent inside CargoMind, a supply-chain risk platform for small and mid-sized importers. "
    "You assess ONE shipment and predict disruptions, cost increases and delays before they happen. "
    "Be concrete and quantitative, grounded in current, verifiable information. Never invent figures, "
    "sources or URLs: if you could not verify something, say so and lower your confidence. "
    "Prefer primary and reputable sources (carriers, port authorities, customs agencies, Drewry, Freightos, "
    "Xeneta, Container News, Lloyd's List, JOC, Reuters, government sites). "
    "Today's date is {today}. Calibrate scores: 0-25 negligible, 25-45 low, 45-65 moderate, 65-80 high, 80+ severe. "
    "likelihood_pct is the probability that this factor materially affects THIS shipment, not the world in general."
)


class FindingOut(BaseModel):
    text: str = Field(description="One specific, factual finding (figures and dates where possible).")
    source_urls: list[str] = Field(description="URLs of web results supporting it; empty if general knowledge.")


class RiskOut(BaseModel):
    score: int = Field(description="Risk score 0-100 for this shipment.")
    headline: str = Field(description="Max 12 words.")
    summary: str = Field(description="2-3 sentences, plain English for a small-business owner.")
    likelihood_pct: int = Field(description="0-100 probability this factor materially disrupts this shipment.")
    delay_days_low: float = Field(description="Extra days of delay if it happens: optimistic.")
    delay_days_likely: float
    delay_days_high: float
    cost_impact_pct_low: float = Field(description="% increase on freight+logistics cost if it happens: optimistic.")
    cost_impact_pct_likely: float
    cost_impact_pct_high: float
    confidence: Literal["low", "medium", "high"]
    findings: list[FindingOut] = Field(description="3 to 6 findings.")
    recommendations: list[str] = Field(description="2 to 4 specific actions for the importer.")


@dataclass
class Context:
    shipment: Shipment
    today: date
    llm: Optional[Claude]
    sources: SourceBook = field(default_factory=SourceBook)
    usage: Usage = field(default_factory=Usage)
    origin: Optional[Place] = None
    dest: Optional[Place] = None
    routes: list[Route] = field(default_factory=list)
    plan: dict = field(default_factory=dict)            # containers / volume plan
    classification: dict = field(default_factory=dict)
    risks: dict[str, RiskAssessment] = field(default_factory=dict)
    forecast: dict = field(default_factory=dict)
    strategy: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    emit: Callable[[dict], Awaitable[None]] | None = None

    @property
    def primary(self) -> Route | None:
        return self.routes[0] if self.routes else None

    @property
    def live(self) -> bool:
        return self.llm is not None

    def arrival_estimate(self) -> date:
        days = self.primary.base_transit_days if self.primary and self.primary.feasible else 30
        return self.shipment.ship_date + timedelta(days=round(days))

    def brief(self) -> str:
        """Compact shipment brief included in every agent prompt."""
        s = self.shipment
        o, d, r = self.origin, self.dest, self.primary
        lines = [
            f"Product: {s.product}" + (f" (quantity {s.quantity:,})" if s.quantity else ""),
            f"Origin: {s.origin} -> resolved {o.name}, {o.country_name} (gateway port {_port(o.port)})" if o else "",
            f"Destination: {s.destination} -> resolved {d.name}, {d.country_name} (gateway port {_port(d.port)})" if d else "",
            f"Mode: {MODE_LABELS[s.mode]}; Incoterm: {s.incoterm}; Handling: {s.handling}",
            f"Weight: {s.weight_kg:,.0f} kg; Volume: {self.plan.get('cbm', 0):,.1f} CBM"
            + (f" ({self.plan['containers']['count']} x {self.plan['containers']['label']})" if self.plan.get("containers") else ""),
            f"Goods value: ${s.value_usd:,.0f}" if s.value_usd else "Goods value: unknown",
            f"Cargo ready / ship date: {s.ship_date.isoformat()}; estimated arrival: {self.arrival_estimate().isoformat()}",
            f"Must arrive by: {s.need_by.isoformat()}" if s.need_by else "",
            f"Already locked/paid: {', '.join(s.locked)}" if s.locked else "",
        ]
        if r and r.feasible:
            lines.append(f"Primary route: {r.name}, ~{r.distance_km / 1.852:,.0f} nm / {r.distance_km:,.0f} km, "
                         f"~{r.base_transit_days:.0f} days door-to-door"
                         + (f", via {', '.join(geo.CHOKEPOINTS[c]['name'] for c in r.chokepoints)}" if r.chokepoints else ""))
        if self.classification.get("hs_code"):
            lines.append(f"HS code (classification agent): {self.classification['hs_code']} - {self.classification.get('hs_description', '')}")
        if s.notes:
            lines.append(f"Importer notes: {s.notes}")
        return "\n".join(l for l in lines if l)

    def system(self, extra: str) -> str:
        return SYSTEM_BASE.format(today=self.today.isoformat()) + "\n\n" + extra


def _port(code: str | None) -> str:
    if not code:
        return "unknown"
    p = geo.PORTS[code]
    return f"{p['name']} ({code})"


def to_assessment(category: str, out: RiskOut, ctx: Context, seen_ids: list[int], data: dict | None = None) -> RiskAssessment:
    """Map LLM output to RiskAssessment, keeping only source URLs that came from actual search results."""
    findings = []
    for f in out.findings[:6]:
        ids = []
        for u in f.source_urls:
            sid = ctx.sources.id_for(u)
            if sid and sid not in ids:
                ids.append(sid)
        findings.append(Finding(text=f.text, source_ids=ids))
    clamp = lambda v, lo, hi: max(lo, min(hi, v))  # noqa: E731
    dl = sorted([clamp(out.delay_days_low, 0, 120), clamp(out.delay_days_likely, 0, 120), clamp(out.delay_days_high, 0, 180)])
    cl = sorted([clamp(out.cost_impact_pct_low, -50, 300), clamp(out.cost_impact_pct_likely, -50, 300), clamp(out.cost_impact_pct_high, -50, 400)])
    return RiskAssessment(
        category=category, score=int(clamp(out.score, 0, 100)), headline=out.headline.strip(),
        summary=out.summary.strip(), likelihood=clamp(out.likelihood_pct, 0, 100) / 100.0,
        delay_days=Triangle(low=dl[0], likely=dl[1], high=dl[2]),
        cost_impact_pct=Triangle(low=cl[0], likely=cl[1], high=cl[2]),
        confidence=out.confidence, findings=findings, recommendations=[r.strip() for r in out.recommendations[:4]],
        data={**(data or {}), "sources_seen": seen_ids}, live=True,
    )


class Agent:
    key: str = ""
    name: str = ""
    kind: Literal["claude_search", "claude", "engine"] = "engine"
    depends: tuple[str, ...] = ()
    description: str = ""

    async def run(self, ctx: Context) -> str:
        """Do the work, store results on ctx, return a one-line detail for the UI."""
        raise NotImplementedError


def now() -> float:
    return time.time()
