"""Orchestrates the agents for one analysis and assembles the final result."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date
from typing import Awaitable, Callable, Optional

from pydantic import BaseModel, Field

from .agents.base import Agent, Context
from .agents.foundation import ClassificationAgent, RouteAgent, offline_classification, resolve_locations, _volume_plan
from .agents.research import RESEARCH_AGENTS
from .agents.strategy import ForecastAgent, StrategyAgent
from .config import settings
from .llm import Claude
from .models import MODE_LABELS, AgentRun, Shipment
from .reference import geo, tables

log = logging.getLogger("cargomind.pipeline")

DISCLAIMER = ("CargoMind forecasts are decision support, not quotes or legal advice. Confirm freight rates with your "
              "forwarder and duties/classification with a licensed customs broker before committing.")


def build_agents(simulations: int) -> list[list[Agent]]:
    return [
        [ClassificationAgent(), RouteAgent()],
        [cls() for cls in RESEARCH_AGENTS],
        [ForecastAgent(simulations)],
        [StrategyAgent()],
    ]


def agent_catalog() -> list[dict]:
    out = []
    for stage, agents in enumerate(build_agents(1)):
        for a in agents:
            out.append({"key": a.key, "name": a.name, "kind": a.kind, "stage": stage + 1, "description": a.description})
    return out


class PlaceHint(BaseModel):
    country_iso2: str = Field(description="ISO 3166-1 alpha-2 country code.")
    city: str
    lat: float
    lon: float


async def _llm_place_hints(ctx: Context) -> dict:
    """Ask Claude to geocode places our reference tables don't know."""
    from .reference import routing
    hints = {}
    for key, text in (("origin", ctx.shipment.origin), ("destination", ctx.shipment.destination)):
        p = routing.resolve_place(text)
        if p.resolved and p.port:
            continue
        try:
            out, _ = await ctx.llm.structured(PlaceHint, model=ctx.llm.s.fast_model, usage=ctx.usage,
                                              system="You geocode place names for a logistics app. Return the most likely city/town and its coordinates.",
                                              prompt=f"Place: {text}", max_tokens=400)
            cc = out.country_iso2.upper()
            hints[key] = {"country": cc if cc in geo.COUNTRIES else None, "lat": out.lat, "lon": out.lon}
        except Exception:  # noqa: BLE001
            log.exception("geocode hint failed")
    return hints


async def run_analysis(shipment: Shipment, emit: Callable[[dict], Awaitable[None]],
                       llm: Optional[Claude] = None, today: Optional[date] = None,
                       simulations: Optional[int] = None) -> dict:
    today = today or date.today()
    ctx = Context(shipment=shipment, today=today, llm=llm, emit=emit)
    stages = build_agents(simulations or settings.simulations)
    runs: dict[str, AgentRun] = {}
    for agents in stages:
        for a in agents:
            runs[a.key] = AgentRun(key=a.key, name=a.name, kind=a.kind)
            if a.kind != "engine" and llm is None:
                runs[a.key].kind = a.kind  # still a Claude agent, running in reference mode
    await emit({"type": "start", "agents": [r.model_dump() for r in runs.values()], "live": llm is not None})

    hints = await _llm_place_hints(ctx) if llm else {}
    resolve_locations(ctx, hints)
    # volume plan needs a density; refined after classification
    _volume_plan(ctx)

    async def run_one(a: Agent):
        r = runs[a.key]
        r.status, r.started_at = "running", time.time()
        await emit({"type": "agent", **r.model_dump()})
        try:
            r.detail = await asyncio.wait_for(a.run(ctx), timeout=settings.agent_timeout_s)
            r.status = "done"
        except Exception as e:  # noqa: BLE001
            log.exception("agent %s failed", a.key)
            r.status, r.error = "error", f"{type(e).__name__}: {str(e)[:200]}"
            r.detail = "Failed - using fallback" if a.key in ("classification",) else "Failed"
            if a.key == "classification":
                ctx.classification = offline_classification(shipment.product, ctx.dest.country if ctx.dest else None, shipment.handling)
                _volume_plan(ctx)
                r.status = "done"
        r.finished_at = time.time()
        if a.key in ctx.risks:
            r.live = ctx.risks[a.key].live
        elif a.key == "classification":
            r.live = bool(ctx.classification.get("live"))
        elif a.key == "strategy":
            r.live = bool(ctx.strategy.get("live"))
        await emit({"type": "agent", **r.model_dump(),
                    "risk": ctx.risks[a.key].model_dump() if a.key in ctx.risks else None})

    for agents in stages:
        if not ctx.routes and agents[0].key in ("forecast",):
            for a in agents:
                runs[a.key].status = "skipped"
                runs[a.key].detail = "No feasible route"
                await emit({"type": "agent", **runs[a.key].model_dump()})
            continue
        await asyncio.gather(*(run_one(a) for a in agents))

    result = assemble(ctx, runs)
    await emit({"type": "done"})
    return result


def assemble(ctx: Context, runs: dict[str, AgentRun]) -> dict:
    s = ctx.shipment
    docs = tables.docs_for(ctx.dest.country if ctx.dest else None, s.product, s.handling, s.mode)
    t = ctx.risks.get("tariff")
    return {
        "shipment": {**s.model_dump(mode="json"), "value_usd": s.value_usd, "mode_label": MODE_LABELS[s.mode]},
        "live": ctx.llm is not None,
        "model": ctx.llm.s.model if ctx.llm else None,
        "today": ctx.today.isoformat(),
        "origin": ctx.origin.to_dict() if ctx.origin else None,
        "destination": ctx.dest.to_dict() if ctx.dest else None,
        "plan": ctx.plan,
        "classification": ctx.classification,
        "risks": {k: v.model_dump() for k, v in ctx.risks.items()},
        "forecast": ctx.forecast,
        "strategy": ctx.strategy,
        "documents": docs,
        "upcoming_changes": (t.data.get("upcoming_changes") if t else []) or [],
        "sourcing": tables.sourcing_for(ctx.origin.country if ctx.origin else None, s.product),
        "chokepoints": {k: v for k, v in geo.CHOKEPOINTS.items()},
        "sources": ctx.sources.items,
        "warnings": list(dict.fromkeys(ctx.warnings)),
        "usage": ctx.usage.to_dict(),
        "agents": [r.model_dump() for r in runs.values()],
        "disclaimer": DISCLAIMER,
    }
