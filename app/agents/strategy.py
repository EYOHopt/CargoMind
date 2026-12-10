"""Stage-3/4: Forecast Engine (deterministic) and Strategy Agent (Claude)."""
from __future__ import annotations

import hashlib
import logging
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from ..forecast import build_forecast
from ..reference import tables
from .base import Agent, Context

log = logging.getLogger("cargomind.agents")

CAT_NAMES = {"freight": "freight market", "port": "port congestion", "weather": "weather", "geopolitical": "geopolitical",
             "tariff": "tariff & compliance", "supplier": "supplier & commodity"}


def forecast_seed(product: str, origin: str, destination: str, ship_date: str) -> int:
    key = "|".join((product, origin, destination, ship_date))
    return int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 10_000


class ForecastAgent(Agent):
    key = "forecast"
    name = "Forecast Engine"
    kind = "engine"
    description = "Landed cost model + Monte Carlo simulation of delays and costs"

    def __init__(self, simulations: int = 5000):
        self.n = simulations

    async def run(self, ctx: Context) -> str:
        if not ctx.primary:
            ctx.forecast = {}
            return "Skipped: no feasible route"
        seed = forecast_seed(ctx.shipment.product, ctx.shipment.origin, ctx.shipment.destination, ctx.shipment.ship_date.isoformat())
        ctx.forecast = build_forecast(ctx, self.n, seed)
        h = ctx.forecast["headline"]
        return (f"{self.n:,} simulations · P50 arrival {h['arrival_p50']} · "
                f"landed cost {h['landed_cost_increase_pct']:+.1f}% vs today")


# ------------------------------------------------------------------ strategy
class ActionOut(BaseModel):
    title: str = Field(description="Imperative, specific action (max ~18 words).")
    why: str = Field(description="One sentence: the risk it addresses, with numbers where possible.")
    days_before_ship: int = Field(description="Days BEFORE the ship date it should be done (negative = after ship date).")
    owner: Literal["you", "supplier", "forwarder", "broker"]
    priority: Literal["critical", "high", "normal"]


class StrategyOut(BaseModel):
    executive_summary: str = Field(description="3-4 sentences for a busy SME owner: verdict, biggest drivers, expected delay and cost impact.")
    verdict: Literal["go", "go_with_caution", "reconsider"]
    recommended_route_key: str = Field(description="key of the route you recommend from the list given.")
    recommendation_reason: str
    key_risks: list[str] = Field(description="Top 3 risks, one line each.")
    actions: list[ActionOut] = Field(description="4-8 actions that are NOT already in the fixed compliance list.")
    questions_for_forwarder: list[str] = Field(description="3-5 sharp questions to ask a freight forwarder or broker.")


def compliance_actions(ctx: Context) -> list[dict]:
    s = ctx.shipment
    d_cc = ctx.dest.country if ctx.dest else None
    fr = ctx.risks.get("freight")
    lead = (fr.data or {}).get("booking_lead_time_days", 28) if fr else 28
    acts = [
        {"title": f"Book {'space and equipment' if s.mode.startswith('ocean') else 'capacity'} with your forwarder and get a written all-in quote",
         "why": "Late bookings get rolled or pay peak surcharges.", "days_before_ship": int(lead), "owner": "forwarder", "priority": "high"},
        {"title": "Confirm HS code, total duty rate and required documents with a licensed customs broker",
         "why": "Misclassification is the most common cause of customs holds and surprise duty bills.", "days_before_ship": max(21, int(lead) - 7),
         "owner": "broker", "priority": "high"},
        {"title": "Arrange cargo insurance for the full CIF value + 10%",
         "why": "Carrier liability is limited and rarely covers the goods' value.", "days_before_ship": 7, "owner": "you", "priority": "normal"},
    ]
    if d_cc == "US" and s.mode.startswith("ocean"):
        acts.append({"title": "File the Importer Security Filing (ISF 10+2) at least 24 hours before loading",
                     "why": "Late or missing ISF can be fined up to $5,000 per violation.", "days_before_ship": 3, "owner": "broker", "priority": "critical"})
    if d_cc == "NG":
        acts.append({"title": "Open Form M through your bank before the goods are shipped",
                     "why": "Goods shipped without an approved Form M face heavy penalties at Nigerian ports.", "days_before_ship": 45, "owner": "you", "priority": "critical"})
    if d_cc in tables.EU_MEMBERS or d_cc == "GB":
        acts.append({"title": "Make sure you have a valid EORI number for customs clearance",
                     "why": "Goods cannot be cleared without one.", "days_before_ship": 30, "owner": "you", "priority": "high"})
    if ctx.classification.get("hazmat"):
        acts.append({"title": "Declare dangerous goods at booking and get carrier DG acceptance (SDS, UN38.3, DG declaration)",
                     "why": "Undeclared DG cargo is refused or heavily fined; not all sailings accept it.", "days_before_ship": int(lead) + 7,
                     "owner": "supplier", "priority": "critical"})
    if s.need_by and ctx.forecast.get("headline", {}).get("on_time_probability") is not None:
        p = ctx.forecast["headline"]["on_time_probability"]
        if p < 0.8:
            acts.append({"title": f"Agree a fallback with your customer: only {p:.0%} chance of arriving by {s.need_by.isoformat()}",
                         "why": "The simulation shows a material chance of missing the need-by date.", "days_before_ship": 30,
                         "owner": "you", "priority": "critical" if p < 0.6 else "high"})
    acts.append({"title": "Track the vessel/flight and pre-clear customs before arrival",
                 "why": "Pre-arrival clearance avoids storage and demurrage at the destination.",
                 "days_before_ship": -max(1, round((ctx.primary.base_transit_days if ctx.primary else 30) - 5)), "owner": "broker", "priority": "normal"})
    return acts


def _dated(ctx: Context, acts: list[dict]) -> list[dict]:
    out = []
    seen = set()
    for a in acts:
        k = a["title"].lower()[:40]
        if k in seen:
            continue
        seen.add(k)
        due = ctx.shipment.ship_date - timedelta(days=int(a["days_before_ship"]))
        out.append({**a, "due": due.isoformat(), "overdue": due < ctx.today})
    out.sort(key=lambda a: a["due"])
    return out


class StrategyAgent(Agent):
    key = "strategy"
    name = "Strategy Agent"
    kind = "claude"
    description = "Executive summary, route choice and dated action plan"

    async def run(self, ctx: Context) -> str:
        fixed = compliance_actions(ctx)
        data = None
        if ctx.llm and ctx.forecast:
            try:
                data = await self._live(ctx, fixed)
            except Exception as e:  # noqa: BLE001
                log.exception("strategy live failed")
                ctx.warnings.append(f"Strategy Agent: live synthesis failed ({type(e).__name__}); used template.")
        if data is None:
            data = self._offline(ctx)
            data["actions"] = _dated(ctx, fixed + data["actions"])
        ctx.strategy = data
        return f"{data['verdict'].replace('_', ' ')} · {len(data['actions'])} actions"

    async def _live(self, ctx: Context, fixed: list[dict]) -> dict:
        f = ctx.forecast
        risks = "\n".join(f"- {k}: {v.score}/100, likelihood {v.likelihood:.0%}, {v.headline}. {v.summary}" for k, v in ctx.risks.items())
        routes = "\n".join(
            f"- key={r['route']['key']}: {r['route']['name']}, P50 {r['sim']['transit_days']['p50']}d (P90 {r['sim']['transit_days']['p90']}d), "
            f"P50 landed ${r['sim']['landed_cost']['p50']:,}, on-time {r['sim']['on_time_probability'] if r['sim']['on_time_probability'] is not None else 'n/a'}"
            f"{' (model favourite)' if r['recommended'] else ''}" for r in f["routes"])
        h = f["headline"]
        fixed_txt = "\n".join(f"- {a['title']} ({a['days_before_ship']} days before ship)" for a in fixed)
        prompt = (f"{ctx.brief()}\n\nOverall risk {f['overall_risk']}/100 ({f['risk_label']}).\nAgent findings:\n{risks}\n\n"
                  f"Simulation ({f['simulations']:,} runs) for the primary route: P50 arrival {h['arrival_p50']}, P90 {h['arrival_p90']}; "
                  f"extra delay P50 {h['delay_days_p50']}d / P90 {h['delay_days_p90']}d; landed cost vs today's baseline "
                  f"{h['landed_cost_increase_pct']:+.1f}% (P90 {h['landed_cost_increase_p90_pct']:+.1f}%).\n"
                  f"Route options:\n{routes}\n\nFixed compliance actions already in the plan (do not repeat):\n{fixed_txt}\n\n"
                  "Write the strategy. Use the numbers above; do not invent new figures.")
        out, _ = await ctx.llm.structured(StrategyOut, system=ctx.system("Role: chief supply-chain strategist. Turn the agents' findings into a decision and a plan."),
                                          prompt=prompt, usage=ctx.usage, sources=ctx.sources, agent=self.key, max_tokens=4000)
        keys = {r["route"]["key"] for r in f["routes"]}
        rec = out.recommended_route_key if out.recommended_route_key in keys else next(r["route"]["key"] for r in f["routes"] if r["recommended"])
        return {"executive_summary": out.executive_summary, "verdict": out.verdict, "recommended_route_key": rec,
                "recommendation_reason": out.recommendation_reason, "key_risks": out.key_risks[:3],
                "actions": _dated(ctx, fixed + [a.model_dump() for a in out.actions[:8]]),
                "questions_for_forwarder": out.questions_for_forwarder[:5], "live": True}

    def _offline(self, ctx: Context) -> dict:
        s, f = ctx.shipment, ctx.forecast
        if not f:
            return {"executive_summary": "No feasible route was found for this shipment, so no forecast could be produced.",
                    "verdict": "reconsider", "recommended_route_key": "", "recommendation_reason": "", "key_risks": [],
                    "actions": [], "questions_for_forwarder": [], "live": False}
        h = f["headline"]
        top = sorted(ctx.risks.values(), key=lambda r: r.score, reverse=True)
        drivers = " and ".join(CAT_NAMES.get(r.category, r.category) for r in top[:2])
        p = h.get("on_time_probability")
        verdict = "reconsider" if f["overall_risk"] >= 72 or (p is not None and p < 0.5) else "go_with_caution" if f["overall_risk"] >= 45 or (p is not None and p < 0.8) else "go"
        nd = lambda iso: (lambda d: f"{d.day} {d:%b %Y}")(date.fromisoformat(iso))  # noqa: E731
        summary = (f"This shipment carries {f['risk_label'].lower()} ({f['overall_risk']}/100), driven mainly by {drivers}. "
                   f"Most likely arrival is {nd(h['arrival_p50'])} (90% chance by {nd(h['arrival_p90'])}), about {h['delay_days_p50']:.0f} days "
                   f"later than a clean run, with landed cost {h['landed_cost_increase_pct']:+.1f}% versus today's baseline "
                   f"(up to {h['landed_cost_increase_p90_pct']:+.1f}% in a bad case).")
        if p is not None:
            summary += f" There is a {'>99%' if p > 0.99 else f'{p:.0%}'} chance of arriving by your need-by date of {nd(s.need_by.isoformat())}."
        best = next((r for r in f["routes"] if r["recommended"]), f["routes"][0])
        acts = []
        for r in [x for x in top if x.category not in ("freight", "tariff")][:3]:
            for rec in r.recommendations[:1]:
                acts.append({"title": rec, "why": f"Addresses {CAT_NAMES.get(r.category, r.category)} risk ({r.score}/100).",
                             "days_before_ship": 35 if r.category in ("supplier", "tariff") else 21, "owner": "you",
                             "priority": "high" if r.score >= 60 else "normal"})
        return {"executive_summary": summary, "verdict": verdict, "recommended_route_key": best["route"]["key"],
                "recommendation_reason": f"{best['route']['name']} gives the best balance of expected landed cost, transit time"
                                         + (" and on-time probability." if p is not None else "."),
                "key_risks": [f"{CAT_NAMES.get(r.category, r.category).title()}: {r.headline}" for r in top[:3]],
                "actions": acts,
                "questions_for_forwarder": [
                    "What is your all-in rate valid through my ship date, and which surcharges are excluded?",
                    "Which sailings/carriers are least likely to be rolled in this window?",
                    "What free time (demurrage/detention days) is included at the destination?",
                    "Can you pre-clear customs so cargo is released on arrival?"],
                "live": False}
