"""Stage-2 research agents. Each one researches live with Claude + web search,
and falls back to a transparent rules-based reference model when no API key is
configured (or a live call fails)."""
from __future__ import annotations

import logging
from datetime import timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .. import costing
from ..models import Finding, RiskAssessment, Triangle
from ..reference import geo, tables
from .base import Agent, Context, RiskOut, to_assessment
from .foundation import candidate_dest_ports

log = logging.getLogger("cargomind.agents")


def _ra(category, score, headline, summary, likelihood, delay, cost, findings, recs, data, confidence="low"):
    return RiskAssessment(
        category=category, score=int(max(0, min(100, score))), headline=headline, summary=summary,
        likelihood=max(0.0, min(1.0, likelihood)), delay_days=Triangle(low=delay[0], likely=delay[1], high=delay[2]),
        cost_impact_pct=Triangle(low=cost[0], likely=cost[1], high=cost[2]), confidence=confidence,
        findings=[Finding(text=f) for f in findings], recommendations=recs, data=data, live=False)


def _combine(probs: list[float]) -> float:
    q = 1.0
    for p in probs:
        q *= (1 - p)
    return 1 - q


def _months(ctx: Context) -> tuple[int, int]:
    return ctx.shipment.ship_date.month, ctx.arrival_estimate().month


class ResearchAgent(Agent):
    kind = "claude_search"
    category = ""
    out_model: type[RiskOut] = RiskOut
    role = ""
    max_searches: int | None = None

    def prompt(self, ctx: Context) -> str:
        raise NotImplementedError

    def data_from(self, out, ctx: Context) -> dict:
        return {}

    def offline(self, ctx: Context) -> RiskAssessment:
        raise NotImplementedError

    async def run(self, ctx: Context) -> str:
        ra = None
        if ctx.llm:
            try:
                out, ids = await ctx.llm.structured(
                    self.out_model, system=ctx.system(self.role), prompt=self.prompt(ctx), search=True,
                    max_searches=self.max_searches, usage=ctx.usage, sources=ctx.sources, agent=self.key)
                ra = to_assessment(self.category, out, ctx, ids, self.data_from(out, ctx))
            except Exception as e:  # noqa: BLE001
                log.exception("%s live research failed", self.key)
                ctx.warnings.append(f"{self.name}: live research failed ({type(e).__name__}); used reference model.")
                ra = self.offline(ctx)
                ra.data["fallback_reason"] = str(e)[:300]
        else:
            ra = self.offline(ctx)
        ctx.risks[self.category] = ra
        return f"risk {ra.score}/100 · {ra.headline}"


# ============================================================== FREIGHT
class FreightOut(RiskOut):
    current_rate_usd: Optional[float] = Field(description="Current market rate for this lane in the unit requested; null if not found.")
    rate_basis: str = Field(description="Which index/quote and date the rate comes from.")
    rate_trend_pct_low: float = Field(description="Expected % change in the rate between today and the ship date: optimistic.")
    rate_trend_pct_likely: float
    rate_trend_pct_high: float
    surcharges: list[str] = Field(description="Surcharges/GRIs/PSS announced or likely for the ship window.")
    booking_lead_time_days: int = Field(description="Recommended days before cargo-ready date to book.")


class FreightAgent(ResearchAgent):
    key = "freight"
    category = "freight"
    name = "Freight Market Agent"
    description = "Current lane rates, GRIs, capacity and rate trend to ship date"
    out_model = FreightOut
    role = ("Role: freight market analyst. Find the CURRENT spot rate for this exact lane and mode (e.g. Drewry WCI, "
            "Freightos FBX, Xeneta, SCFI, carrier GRI/PSS announcements, TAC/air indices), the capacity picture "
            "(blank sailings, rolled cargo, equipment shortages) and forecast the rate trend to the ship date. "
            "The likelihood/delay/cost fields describe the risk of being rolled, squeezed or surcharged on this booking.")

    def prompt(self, ctx):
        b = costing.baseline_rate(ctx)
        unit = {"per_feu": "USD per 40ft container (FEU)", "per_cbm": "USD per CBM (LCL)", "per_kg": "USD per kg (air)",
                "per_truck": "USD per full truck"}[b["unit"]]
        return (f"{ctx.brief()}\n\nOur reference baseline is ${b['rate']:,} {unit} ({b['basis']}); it may be stale. "
                f"Report current_rate_usd in {unit} for the main leg only (no local charges). "
                "Search for the latest index readings and carrier announcements for this lane.")

    def data_from(self, out: FreightOut, ctx):
        b = costing.baseline_rate(ctx)
        rate = out.current_rate_usd
        # guard against unit mix-ups: accept only within a sane band of the baseline
        if rate is not None and not (0.25 * b["rate"] <= rate <= 4 * b["rate"]):
            rate = None
        t = sorted([out.rate_trend_pct_low, out.rate_trend_pct_likely, out.rate_trend_pct_high])
        return {"unit": b["unit"], "current_rate_usd": rate, "baseline_rate_usd": b["rate"], "rate_basis": out.rate_basis,
                "rate_trend_pct": {"low": max(-60, t[0]), "likely": t[1], "high": min(200, t[2])},
                "surcharges": out.surcharges[:6], "booking_lead_time_days": max(3, min(90, out.booking_lead_time_days))}

    def offline(self, ctx):
        s = ctx.shipment
        b = costing.baseline_rate(ctx)
        m, _ = _months(ctx)
        asia = ctx.origin and tables.trade_region(ctx.origin.country) in ("ASIA", "SASIA")
        horizon = (s.ship_date - ctx.today).days
        peak = asia and m in (8, 9, 10)
        prelny = asia and m in (11, 12, 1)
        if peak:
            trend, why = (0, 8, 22), "ship date falls in the Asia export peak season"
        elif prelny:
            trend, why = (-3, 5, 15), "pre-Lunar New Year rush typically lifts Asia export rates"
        elif asia and m in (2, 3):
            trend, why = (-12, -4, 4), "post-Lunar New Year slack usually softens rates"
        else:
            trend, why = (-8, 0, 8), "no strong seasonal driver"
        if horizon > 75:
            trend = (trend[0] - 5, trend[1], trend[2] + 8)
        red_sea = ctx.primary and ({"suez", "bab_el_mandeb"} & set(ctx.primary.chokepoints))
        score = 30 + (18 if peak else 8 if prelny else 0) + (10 if red_sea else 0) + (5 if horizon > 75 else 0)
        lik = 0.35 if peak else 0.2 if prelny else 0.12
        unit = {"per_feu": "per 40ft", "per_cbm": "per CBM", "per_kg": "per kg", "per_truck": "per truck"}[b["unit"]]
        findings = [f"Reference baseline for this lane: ${b['rate']:,} {unit} ({b['basis']}).",
                    f"Seasonality: {why}; expected rate change to ship date {trend[1]:+.0f}% (range {trend[0]:+.0f}% to {trend[2]:+.0f}%)."]
        if red_sea:
            findings.append("Route transits the Red Sea/Suez corridor, where war-risk and diversion surcharges have been applied since 2024.")
        if horizon > 75:
            findings.append(f"Ship date is {horizon} days out, so rate uncertainty is wider than usual.")
        recs = [f"Request quotes from 2-3 forwarders and book {'5-6' if peak else '3-4'} weeks before cargo-ready date.",
                "Ask for a fixed all-in rate valid through the ship date, including PSS/GRI clauses."]
        data = {"unit": b["unit"], "current_rate_usd": None, "baseline_rate_usd": b["rate"], "rate_basis": b["basis"],
                "rate_trend_pct": {"low": trend[0], "likely": trend[1], "high": trend[2]}, "surcharges": [],
                "booking_lead_time_days": 42 if peak else 28}
        return _ra("freight", score, "Peak-season rate pressure" if peak else "Rates broadly stable for this window",
                   f"Freight is estimated from reference lane rates. Expect {trend[1]:+.0f}% to the ship date; the main risk is being rolled or surcharged if you book late.",
                   lik, (2, 5, 9), (3, 8, 18), findings, recs, data)


# ============================================================== PORTS
class PortStatus(BaseModel):
    code: str = Field(description="The UN/LOCODE given in the prompt.")
    congestion_score: int = Field(description="0-100 current congestion/dwell pressure.")
    vessel_wait_days: float
    container_dwell_days: float
    note: str


class PortOut(RiskOut):
    ports: list[PortStatus] = Field(description="One entry for EVERY port code listed in the prompt.")
    labour_risk: str = Field(description="Strikes, labour negotiations or industrial action relevant to the window; 'none known' if none.")


class PortAgent(ResearchAgent):
    key = "port"
    category = "port"
    name = "Port & Congestion Agent"
    description = "Origin/destination port congestion, dwell times, labour, alternative ports"
    out_model = PortOut
    role = ("Role: port operations analyst. Research current vessel waiting times, berth congestion, yard utilisation, "
            "container dwell, customs backlogs, and strikes or labour negotiations at the listed ports. "
            "Compare the alternative discharge ports so the importer can pick the best one.")

    def ports_to_check(self, ctx) -> list[str]:
        out = []
        if ctx.origin and ctx.origin.port:
            out.append(ctx.origin.port)
        for c in candidate_dest_ports(ctx):
            if c not in out:
                out.append(c)
        return out

    def prompt(self, ctx):
        lst = "\n".join(f"- {c}: {geo.PORTS[c]['name']}, {geo.COUNTRIES[geo.PORTS[c]['country']][0]}"
                        + (" (origin)" if ctx.origin and c == ctx.origin.port else "") for c in self.ports_to_check(ctx))
        extra = " This is an air shipment: also consider airport cargo terminal/customs backlogs." if ctx.shipment.mode == "air" else ""
        return f"{ctx.brief()}\n\nAssess these ports for the shipment window:\n{lst}\n{extra}"

    def data_from(self, out: PortOut, ctx):
        valid = set(self.ports_to_check(ctx))
        ports = {p.code.upper(): {"congestion": max(0, min(100, p.congestion_score)), "wait_days": max(0, p.vessel_wait_days),
                                  "dwell_days": max(0, p.container_dwell_days), "note": p.note}
                 for p in out.ports if p.code.upper() in valid}
        for c in valid:  # fill gaps with priors
            ports.setdefault(c, _port_prior(c))
        return {"ports": ports, "labour_risk": out.labour_risk}

    def offline(self, ctx):
        ports = {c: _port_prior(c) for c in self.ports_to_check(ctx)}
        dp = ctx.dest.port if ctx.dest else None
        op = ctx.origin.port if ctx.origin else None
        dc = ports.get(dp, {"congestion": tables.DEFAULT_CONGESTION})["congestion"]
        oc = ports.get(op, {"congestion": tables.DEFAULT_CONGESTION})["congestion"]
        score = round(max(dc, oc * 0.75))
        lik = min(0.7, dc / 100 * 0.8)
        findings = [f"{geo.PORTS[c]['name']}: typical congestion index {v['congestion']}/100, ~{v['wait_days']:.0f} day vessel wait, ~{v['dwell_days']:.0f} day container dwell (reference profile)."
                    for c, v in ports.items() if c in (dp, op)]
        better = sorted((c for c in ports if c not in (op,)), key=lambda c: ports[c]["congestion"])
        if better and better[0] != dp:
            findings.append(f"{geo.PORTS[better[0]]['name']} usually runs less congested than {geo.PORTS[dp]['name'] if dp else 'the primary port'}.")
        return _ra("port", score, "Destination port congestion risk" if dc >= 50 else "Port conditions typically manageable",
                   "Port conditions are estimated from typical congestion profiles, not live data.",
                   lik, (1, 2 + dc / 15, 4 + dc / 7), (1, 3 + dc / 20, 8 + dc / 8), findings,
                   ["Ask your forwarder for the current berth/vessel queue at the discharge port two weeks before arrival.",
                    "Pre-file customs so cargo can clear on arrival and avoid storage and demurrage."],
                   {"ports": ports, "labour_risk": "Unknown offline - check for active labour negotiations."})


def _port_prior(code: str) -> dict:
    c = tables.PORT_CONGESTION_PRIOR.get(code, tables.DEFAULT_CONGESTION)
    return {"congestion": c, "wait_days": round(c / 18, 1), "dwell_days": round(2 + c / 12, 1), "note": "Reference profile"}


# ============================================================== WEATHER
class Hazard(BaseModel):
    name: str
    where: str
    when: str
    severity: Literal["low", "medium", "high"]


class WeatherOut(RiskOut):
    hazards: list[Hazard]


class WeatherAgent(ResearchAgent):
    key = "weather"
    category = "weather"
    name = "Weather & Climate Agent"
    description = "Seasonal hazards and active forecasts along the route and at both ends"
    out_model = WeatherOut
    max_searches = 2
    role = ("Role: marine and logistics meteorologist. Identify weather and climate hazards along the route and at origin/"
            "destination during the shipment window: typhoons/hurricanes/cyclones, monsoon, winter storms, fog, "
            "low river/canal water, heat. If the departure is within ~14 days use current forecasts and active storms; "
            "otherwise use seasonal climatology and any seasonal outlooks.")

    def prompt(self, ctx):
        arr = ctx.arrival_estimate()
        return (f"{ctx.brief()}\n\nShipment window: departs {ctx.shipment.ship_date.isoformat()}, arrives ~{arr.isoformat()}. "
                f"Assess weather risk for the voyage and both ends.")

    def data_from(self, out: WeatherOut, ctx):
        return {"hazards": [h.model_dump() for h in out.hazards[:6]]}

    def offline(self, ctx):
        dep_m, arr_m = _months(ctx)
        o_cc = ctx.origin.country if ctx.origin else None
        d_cc = ctx.dest.country if ctx.dest else None
        d_east = ctx.dest and ctx.dest.port and geo.PORTS[ctx.dest.port]["lon"] > -100
        hits = []
        for e in tables.SEASONAL:
            if e["kind"] != "weather":
                continue
            o_lat = geo.PORTS[ctx.origin.port]["lat"] if ctx.origin and ctx.origin.port else 0
            d_lat = geo.PORTS[ctx.dest.port]["lat"] if ctx.dest and ctx.dest.port else 0
            if e.get("min_lat") and not (o_cc in e["ports"] and o_lat >= e["min_lat"]) and not (d_cc in e["ports"] and d_lat >= e["min_lat"]):
                continue
            if o_cc in e["ports"] and dep_m in e["months"]:
                hits.append((e, f"at origin around {ctx.shipment.ship_date:%b %Y}"))
            elif d_cc in e["ports"] and arr_m in e["months"] and (not e.get("only_east") or d_east):
                hits.append((e, f"at destination around {ctx.arrival_estimate():%b %Y}"))
        if ctx.primary and "cape" in ctx.primary.chokepoints and (dep_m in (5, 6, 7, 8) or arr_m in (6, 7, 8)):
            hits.append(({"label": "Southern-winter storms off the Cape of Good Hope", "prob": 0.25, "delay": (1, 2, 4)}, "on the Cape routing"))
        if not hits:
            return _ra("weather", 18, "No major seasonal weather hazard expected",
                       "No significant seasonal hazards match this route and window in the reference calendar.",
                       0.05, (0, 1, 2), (0, 1, 2), ["No typhoon, hurricane, monsoon or winter-storm season overlaps this window on this lane."],
                       ["Re-check forecasts 7-10 days before departure."], {"hazards": []})
        lik = _combine([h[0]["prob"] for h in hits])
        delay = max((h[0]["delay"] for h in hits), key=lambda d: d[1])
        hazards = [{"name": h[0]["label"], "where": h[1], "when": h[1], "severity": "high" if h[0]["prob"] >= 0.3 else "medium"} for h in hits]
        return _ra("weather", 25 + 55 * lik, hits[0][0]["label"],
                   f"{len(hits)} seasonal hazard(s) overlap this shipment window (reference climatology).",
                   lik, delay, (0, 2, 6), [f"{h[0]['label']} {h[1]}." for h in hits],
                   ["Add a weather buffer of " + f"{delay[1]:.0f}-{delay[2]:.0f} days to delivery commitments.",
                    "Monitor carrier advisories in the week before departure and arrival."], {"hazards": hazards})


# ============================================================== GEOPOLITICAL
class ChokepointStatus(BaseModel):
    key: str = Field(description="One of the chokepoint keys given in the prompt.")
    status: Literal["normal", "elevated", "disrupted"]
    note: str


class GeoOut(RiskOut):
    chokepoints: list[ChokepointStatus]
    carriers_diverting: bool = Field(description="True if major carriers currently divert away from this route's main corridor.")
    sanctions_or_controls: list[str] = Field(description="Sanctions, export controls or trade restrictions that touch this shipment; empty if none.")


GEO_STATUS = {"normal": (0.03, (0, 1, 2), (0, 0, 1)), "elevated": (0.25, (2, 5, 10), (2, 6, 15)),
              "disrupted": (0.7, (7, 12, 18), (8, 15, 30))}


class GeopoliticalAgent(ResearchAgent):
    key = "geopolitical"
    category = "geopolitical"
    name = "Geopolitical & Security Agent"
    description = "Chokepoints, conflicts, diversions, sanctions and trade tensions"
    out_model = GeoOut
    role = ("Role: geopolitical and maritime security analyst. Check the current status of every chokepoint on the route "
            "(attacks, closures, diversions, war-risk premiums, canal restrictions), trade tensions between origin and "
            "destination, sanctions/export controls, and airspace closures for air freight.")

    def prompt(self, ctx):
        cps = ctx.primary.chokepoints if ctx.primary else []
        lst = ", ".join(f"{c} ({geo.CHOKEPOINTS[c]['name']})" for c in cps) or "none (no major chokepoints)"
        alts = "; ".join(f"{r.name}: {', '.join(r.chokepoints) or 'no chokepoints'}" for r in ctx.routes[1:])
        return f"{ctx.brief()}\n\nChokepoints on the primary route: {lst}.\nAlternative routes: {alts or 'none'}."

    def data_from(self, out: GeoOut, ctx):
        valid = set(geo.CHOKEPOINTS)
        cps = {c.key: {"status": c.status, "note": c.note} for c in out.chokepoints if c.key in valid}
        return {"chokepoints": cps, "carriers_diverting": out.carriers_diverting,
                "sanctions_or_controls": out.sanctions_or_controls[:5]}

    def offline(self, ctx):
        cps = ctx.primary.chokepoints if ctx.primary else []
        probs, findings, status = [], [], {}
        worst = None
        for c in cps:
            pr = tables.CHOKEPOINT_PRIORS.get(c)
            if not pr:
                continue
            probs.append(pr["prob"])
            st = "disrupted" if pr["prob"] >= 0.4 else "elevated" if pr["prob"] >= 0.12 else "normal"
            status[c] = {"status": st, "note": pr["note"]}
            if st != "normal":
                findings.append(f"{geo.CHOKEPOINTS[c]['name']}: {pr['note']}")
            if worst is None or pr["prob"] > tables.CHOKEPOINT_PRIORS[worst]["prob"]:
                worst = c
        o_cc, d_cc = (ctx.origin.country if ctx.origin else None), (ctx.dest.country if ctx.dest else None)
        extra = 0
        if {o_cc, d_cc} == {"CN", "US"}:
            extra = 12
            findings.append("US-China trade relations remain volatile; tariff and export-control actions can change at short notice.")
        if ctx.shipment.mode == "air" and {tables.trade_region(o_cc), tables.trade_region(d_cc)} >= {"ASIA", "EUR"}:
            findings.append("Europe-Asia air cargo routes avoid Russian airspace, adding flight time and capacity constraints.")
            extra += 5
        lik = _combine(probs)
        pr = tables.CHOKEPOINT_PRIORS.get(worst) if worst else None
        if not findings:
            findings.append("No high-risk chokepoints on the primary route.")
        return _ra("geopolitical", 12 + 70 * lik + extra,
                   f"{geo.CHOKEPOINTS[worst]['name']} exposure" if worst and lik > 0.15 else "Low geopolitical exposure",
                   "Assessed from reference chokepoint risk profiles, not live news.", lik,
                   pr["delay"] if pr else (0, 1, 2), pr["cost"] if pr else (0, 0, 1), findings,
                   (["Ask carriers whether your sailing is routed via the Cape and price both options.",
                     "Confirm war-risk surcharges are included in the quote."] if lik > 0.3 else
                    ["Keep an eye on news for the lane in the weeks before departure."]),
                   {"chokepoints": status, "carriers_diverting": lik > 0.5, "sanctions_or_controls": []})


# ============================================================== TARIFF
class AdditionalDuty(BaseModel):
    name: str
    rate_pct: float
    applies: bool = Field(description="True if it applies to this product/origin; false if only a risk.")
    note: str


class FeeOut(BaseModel):
    name: str
    pct_of_value: Optional[float]
    flat_usd: Optional[float]


class TariffOut(RiskOut):
    hs_code_used: str
    mfn_rate_pct: Optional[float] = Field(description="Base/MFN duty % in the destination for this HS code.")
    additional_duties: list[AdditionalDuty] = Field(description="Section 301/232, IEEPA, anti-dumping, safeguard, retaliatory etc.")
    total_duty_rate_pct: float = Field(description="Total ad-valorem duty % that applies today (MFN + applicable additional).")
    import_vat_pct: Optional[float]
    other_fees: list[FeeOut]
    preference: str = Field(description="Any FTA/GSP preference available and its conditions, or 'none'.")
    upcoming_changes: list[str] = Field(description="Announced or likely tariff/regulatory changes before arrival.")


class TariffAgent(ResearchAgent):
    key = "tariff"
    category = "tariff"
    name = "Tariff & Compliance Agent"
    description = "Duty rate, additional tariffs, VAT, fees, upcoming changes"
    out_model = TariffOut
    max_searches = 4
    role = ("Role: customs and trade-compliance specialist. Determine the duty that applies TODAY to this HS code from "
            "this origin into this destination, including any additional tariffs (e.g. US Section 301/232/IEEPA, EU "
            "anti-dumping, safeguards, retaliatory duties), import VAT/GST, mandatory fees, preferences, and changes "
            "announced or likely before arrival. Use official tariff schedules and agency notices where possible. "
            "For this agent, cost_impact_pct_* means ADDITIONAL DUTY in percentage points of goods value if a change "
            "hits before entry, and likelihood_pct is the chance of such a change.")

    def prompt(self, ctx):
        hs = ctx.classification.get("hs_code") or "unknown"
        return (f"{ctx.brief()}\n\nHS code to use: {hs}. Origin country of goods: "
                f"{ctx.origin.country_name if ctx.origin else ctx.shipment.origin}. Destination: "
                f"{ctx.dest.country_name if ctx.dest else ctx.shipment.destination}.")

    def data_from(self, out: TariffOut, ctx):
        add = [a.model_dump() for a in out.additional_duties[:6]]
        total = out.total_duty_rate_pct
        if total is None or total < 0 or total > 400:
            total = (out.mfn_rate_pct or 0) + sum(a["rate_pct"] for a in add if a["applies"])
        return {"hs_code": out.hs_code_used, "mfn_rate_pct": out.mfn_rate_pct, "additional_duties": add,
                "total_duty_rate_pct": round(total, 2), "import_vat_pct": out.import_vat_pct,
                "other_fees": [f.model_dump() for f in out.other_fees[:5]], "preference": out.preference,
                "upcoming_changes": out.upcoming_changes[:5], "duty_rate_known": True}

    def offline(self, ctx):
        s = ctx.shipment
        o_cc = ctx.origin.country if ctx.origin else None
        d_cc = ctx.dest.country if ctx.dest else None
        hs = tables.hs_guess(s.product, d_cc)
        mfn = hs["mfn_rate"]
        known = mfn is not None
        if mfn is None:
            mfn = 5.0
        vat = tables.IMPORT_VAT.get(d_cc or "")
        add, findings, score, lik, pp = [], [], 30, 0.08, (0, 1, 3)
        findings.append(f"Base duty for HS {hs['hs_code'] or '(unclassified)'} into {ctx.dest.country_name if ctx.dest else 'destination'}: "
                        f"{mfn:g}%" + (" (reference rate)" if known else " (placeholder; classification unknown)") + ".")
        if o_cc in ("CN", "HK") and d_cc == "US":
            add.append({"name": "Additional US tariffs on China-origin goods (Section 301 and other actions)", "rate_pct": 0.0,
                        "applies": True, "note": "Rates have changed repeatedly since 2025 and are not modelled offline. Verify before costing."})
            findings.append("China-origin goods into the US face additional tariffs that change frequently; they are NOT included in this offline estimate.")
            score, lik, pp = 80, 0.35, (0, 10, 30)
        elif d_cc == "US":
            findings.append("US tariff policy has been volatile since 2025; check for reciprocal or country-specific duties on this origin.")
            score, lik, pp = 55, 0.25, (0, 5, 15)
        if vat:
            findings.append(f"Import VAT/GST {vat:g}% on the customs value plus duty (usually recoverable if you are VAT-registered).")
        if not known:
            score += 10
        return _ra("tariff", score, "Duty rate needs verification" if not known or add else "Duty exposure is predictable",
                   "Tariffs estimated from a reference table" + ("; additional duties for this origin are not modelled offline." if add else "."),
                   lik, (0, 1, 3), pp, findings,
                   ["Confirm the HS code and total duty with a licensed customs broker before you place the order.",
                    "Check whether a free-trade agreement or preference could reduce duty (needs a valid certificate of origin)."],
                   {"hs_code": hs["hs_code"], "mfn_rate_pct": mfn, "additional_duties": add, "total_duty_rate_pct": mfn,
                    "import_vat_pct": vat, "other_fees": [], "preference": "Unknown offline", "upcoming_changes": [],
                    "duty_rate_known": known and not add})


# ============================================================== SUPPLIER & COMMODITY
class MaterialTrend(BaseModel):
    name: str
    trend: Literal["falling", "stable", "rising"]
    change_pct_90d: Optional[float]
    note: str


class SupplierOut(RiskOut):
    materials: list[MaterialTrend]
    origin_events: list[str] = Field(description="Holidays, power rationing, labour, regulation or disasters at origin that hit production in the window.")
    goods_cost_change_pct_low: float = Field(description="Expected % change in the goods price if not yet locked: optimistic.")
    goods_cost_change_pct_likely: float
    goods_cost_change_pct_high: float
    fx_note: str


class SupplierAgent(ResearchAgent):
    key = "supplier"
    category = "supplier"
    name = "Supplier & Commodity Agent"
    description = "Input-material prices, factory calendar and origin production risks"
    out_model = SupplierOut
    role = ("Role: procurement and commodity analyst. Research current price trends for the product's main input "
            "materials, origin-country production disruptions in the production window (public holidays, power "
            "rationing, labour shortages, new regulations, disasters) and currency moves that change the goods price. "
            "Delay fields mean late cargo readiness; cost fields here mean % change in logistics cost (usually small).")

    def prompt(self, ctx):
        mats = ", ".join(f"{m['name']} (~{m['share_pct']:.0f}%)" for m in ctx.classification.get("materials", [])) or "unknown"
        start = ctx.shipment.ship_date - timedelta(days=45)
        return (f"{ctx.brief()}\n\nMain cost inputs: {mats}.\nProduction window: about {start.isoformat()} to "
                f"{ctx.shipment.ship_date.isoformat()}.")

    def data_from(self, out: SupplierOut, ctx):
        g = sorted([out.goods_cost_change_pct_low, out.goods_cost_change_pct_likely, out.goods_cost_change_pct_high])
        return {"materials": [m.model_dump() for m in out.materials[:6]], "origin_events": out.origin_events[:5],
                "goods_cost_change_pct": {"low": max(-50, g[0]), "likely": g[1], "high": min(100, g[2])}, "fx_note": out.fx_note}

    def offline(self, ctx):
        m = ctx.shipment.ship_date.month
        prev = (m - 2) % 12 + 1
        o_cc = ctx.origin.country if ctx.origin else None
        hits = [e for e in tables.SEASONAL if e["kind"] == "supplier" and o_cc in e["ports"] and (m in e["months"] or prev in e["months"])]
        mats = [{"name": x["name"], "trend": "stable", "change_pct_90d": None, "note": "Not tracked offline"} for x in ctx.classification.get("materials", [])]
        lik = _combine([e["prob"] for e in hits]) if hits else 0.1
        delay = max((e["delay"] for e in hits), key=lambda d: d[1]) if hits else (1, 3, 7)
        findings = [f"{e['label']} overlaps the production window." for e in hits] or ["No major origin holiday overlaps the production window."]
        findings.append("Input-material price trends are not tracked offline; ask the supplier how long the quote is valid.")
        return _ra("supplier", 25 + 50 * lik + (5 if not ctx.shipment.locked or "goods" not in ctx.shipment.locked else 0),
                   hits[0]["label"] if hits else "Normal production calendar",
                   "Supplier risk estimated from the origin holiday calendar and generic factory lead-time slippage.",
                   lik, delay, (0, 1, 3), findings,
                   ["Agree a cargo-ready date with a penalty or discount for late readiness.",
                    "Lock the unit price (or add an escalation cap) before production starts."],
                   {"materials": mats, "origin_events": [e["label"] for e in hits],
                    "goods_cost_change_pct": {"low": -2, "likely": 1, "high": 5}, "fx_note": "Not assessed offline."})


RESEARCH_AGENTS = [FreightAgent, PortAgent, WeatherAgent, GeopoliticalAgent, TariffAgent, SupplierAgent]
