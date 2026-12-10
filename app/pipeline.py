"""Orchestrates the agents for one analysis and assembles the final result."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, timedelta
from typing import Awaitable, Callable, Optional

from pydantic import BaseModel, Field

from .agents.base import Agent, Context
from .agents.foundation import ClassificationAgent, RouteAgent, offline_classification, resolve_locations, _volume_plan
from .agents.research import RESEARCH_AGENTS
from .agents.strategy import ForecastAgent, StrategyAgent, forecast_seed
from .forecast import build_forecast
from .models import RiskAssessment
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


def what_if(result: dict, changes: dict, today: date, simulations: int) -> dict:
    """Re-run the forecast engine for a saved analysis with changed inputs.

    Uses the risk research already stored in the analysis, so it is instant and costs nothing.
    Raises ValueError with a readable message for invalid scenarios.
    """
    base = result["shipment"]
    data = {k: base[k] for k in Shipment.model_fields if k in base}
    orig_ship = date.fromisoformat(base["ship_date"])
    shift = int(changes.get("shift_days") or 0)
    if shift:
        data["ship_date"] = (orig_ship + timedelta(days=shift)).isoformat()
    if changes.get("clear_need_by"):
        data["need_by"] = None
    elif changes.get("need_by"):
        data["need_by"] = changes["need_by"]
    if changes.get("incoterm"):
        data["incoterm"] = changes["incoterm"]
    if changes.get("locked") is not None:
        data["locked"] = changes["locked"]
    shipment = Shipment.model_validate(data)
    if shipment.ship_date < today:
        raise ValueError("That ship date is in the past.")
    if shipment.need_by and shipment.need_by <= shipment.ship_date:
        raise ValueError("The need-by date must be after the ship date.")
    ctx = Context(shipment=shipment, today=today, llm=None)
    hints = {}
    for key in ("origin", "destination"):
        p = result.get(key) or {}
        hints[key] = {"country": p.get("country"), "lat": p.get("lat"), "lon": p.get("lon"), "port": p.get("port")}
    resolve_locations(ctx, hints)
    ctx.classification = result.get("classification") or {}
    _volume_plan(ctx)
    ctx.risks = {k: RiskAssessment.model_validate(v) for k, v in (result.get("risks") or {}).items()}
    if not ctx.primary:
        raise ValueError("No feasible route for this scenario.")
    # same random seed as the saved analysis, so differences come from your changes, not from chance
    seed = forecast_seed(base["product"], base["origin"], base["destination"], base["ship_date"])
    f = build_forecast(ctx, simulations, seed)
    routes = [{"key": r["route"]["key"], "name": r["route"]["name"], "recommended": r["recommended"],
               "transit_days": r["sim"]["transit_days"], "arrival": r["sim"]["arrival"],
               "landed_cost": r["sim"]["landed_cost"], "on_time_probability": r["sim"]["on_time_probability"]}
              for r in f["routes"]]
    return {"scenario": {"ship_date": shipment.ship_date.isoformat(),
                         "need_by": shipment.need_by.isoformat() if shipment.need_by else None,
                         "incoterm": shipment.incoterm, "locked": shipment.locked, "shift_days": shift},
            "headline": f["headline"], "routes": routes}
