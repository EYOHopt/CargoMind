"""Forecast engine: landed-cost model + Monte Carlo simulation of delays and costs.

Every random draw comes from distributions the agents produced (likelihood,
delay triangle, cost triangle) or from reference tables, so the numbers are
traceable and reproducible (seeded per analysis).
"""
from __future__ import annotations

import math
import random
from datetime import timedelta

from . import costing
from .agents.research import GEO_STATUS
from .models import RiskAssessment
from .reference import geo, routing, tables
from .reference.routing import Route

CATEGORY_WEIGHTS = {"freight": 0.2, "port": 0.15, "weather": 0.12, "geopolitical": 0.2, "tariff": 0.18, "supplier": 0.15}
MODE_FACTORS = {  # (likelihood factor, delay factor) by category for non-ocean modes
    "air": {"port": (0.3, 0.3), "weather": (0.5, 0.3), "freight": (0.8, 0.4), "supplier": (1, 1)},
    "rail": {"port": (0.2, 0.5), "weather": (0.5, 0.6), "freight": (0.8, 0.6), "supplier": (1, 1)},
    "road": {"port": (0.1, 0.3), "weather": (0.6, 0.5), "freight": (0.6, 0.4), "supplier": (1, 1)},
}
DEMURRAGE_PER_UNIT_DAY = 110  # detention/demurrage/storage beyond free time, per container per day


def tri(rng: random.Random, lo: float, mode: float, hi: float) -> float:
    if hi <= lo:
        return mode
    mode = min(max(mode, lo), hi)
    return rng.triangular(lo, hi, mode)


def pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    k = (len(values) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    return values[f] if f == c else values[f] + (values[c] - values[f]) * (k - f)


def _chokepoint_profile(cps: list[str], geo_data: dict) -> list[tuple[float, tuple, tuple]]:
    statuses = (geo_data or {}).get("chokepoints", {})
    out = []
    for c in cps:
        if c in statuses:
            p, d, k = GEO_STATUS[statuses[c]["status"]]
            # keep the reference delay shape for well-known chokepoints
            pr = tables.CHOKEPOINT_PRIORS.get(c)
            if pr and statuses[c]["status"] != "normal":
                d, k = pr["delay"], pr["cost"]
        else:
            pr = tables.CHOKEPOINT_PRIORS.get(c, {"prob": 0.03, "delay": (0, 1, 2), "cost": (0, 0, 1)})
            p, d, k = pr["prob"], pr["delay"], pr["cost"]
        out.append((p, d, k))
    return out


def _combined(profile) -> float:
    q = 1.0
    for p, _, _ in profile:
        q *= 1 - p
    return 1 - q


def route_risks(ctx, route: Route) -> dict[str, tuple[float, tuple, tuple]]:
    """(likelihood, delay triangle, cost triangle) per category, adjusted for this route/mode."""
    risks: dict[str, RiskAssessment] = ctx.risks
    out = {}
    primary = ctx.primary
    for cat, ra in risks.items():
        if cat == "tariff":
            continue
        p = ra.likelihood
        d = (ra.delay_days.low, ra.delay_days.likely, ra.delay_days.high)
        k = (ra.cost_impact_pct.low, ra.cost_impact_pct.likely, ra.cost_impact_pct.high)
        if cat == "geopolitical" and route is not primary:
            gd = ra.data or {}
            prim = _combined(_chokepoint_profile(primary.chokepoints if primary else [], gd))
            alt_prof = _chokepoint_profile(route.chokepoints, gd)
            alt = _combined(alt_prof)
            if route.mode == "rail":
                p, d, k = 0.2, (2, 5, 12), (2, 6, 15)
            elif prim > 0.02:
                p = max(0.03, p * (alt / prim))
                if alt_prof:
                    worst = max(alt_prof, key=lambda x: x[0])
                    d, k = worst[1], worst[2]
            else:
                p = min(p, max(0.03, alt))
        f = MODE_FACTORS.get(route.mode, {}).get(cat)
        if f:
            p *= f[0]
            d = tuple(x * f[1] for x in d)
        out[cat] = (min(0.95, p), d, k)
    return out


def cost_components(ctx, route: Route, unit_rate: float | None, unit: str | None, alt_factor: float = 1.0) -> dict:
    s = ctx.shipment
    pays = costing.INCOTERM_PAYS[s.incoterm]
    goods = s.value_usd
    mf = costing.main_freight(ctx, route, unit_rate, unit)
    freight = mf["amount"] * alt_factor
    lc = costing.local_charges(ctx, route)
    insurance = tables.INSURANCE_RATE * 1.1 * (goods + freight)
    d_cc = ctx.dest.country if ctx.dest else None
    t = (ctx.risks.get("tariff").data if ctx.risks.get("tariff") else {}) or {}
    duty_rate = float(t.get("total_duty_rate_pct") or 0.0)
    basis = costing.duty_basis(d_cc)
    customs_value = goods if basis == "FOB" else goods + freight + insurance
    duty = customs_value * duty_rate / 100.0
    fees = costing.fees(d_cc, customs_value, s.mode)
    vat_rate = t.get("import_vat_pct")
    if vat_rate is None:
        vat_rate = tables.IMPORT_VAT.get(d_cc or "")
    vat = (customs_value + duty) * (vat_rate or 0) / 100.0
    comps = [
        {"key": "origin_inland", "label": "Pickup / origin trucking", "amount": lc["origin_inland"]},
        {"key": "origin", "label": "Origin local charges (THC, docs, export clearance)", "amount": lc["origin"]},
        {"key": "freight", "label": f"Main freight ({mf['quantity']})", "amount": freight},
        {"key": "insurance", "label": "Cargo insurance", "amount": insurance},
        {"key": "destination", "label": "Destination local charges (THC, D/O, handling)", "amount": lc["destination"]},
        {"key": "dest_inland", "label": "Delivery trucking to final destination", "amount": lc["dest_inland"]},
        {"key": "duty", "label": f"Import duty ({duty_rate:g}% on {basis} value)", "amount": duty},
        {"key": "fees", "label": "Customs fees", "amount": sum(f["amount"] for f in fees)},
        {"key": "brokerage", "label": "Customs brokerage", "amount": tables.CUSTOMS_BROKERAGE if route.mode != "road" or ctx.origin.country != ctx.dest.country else 0},
    ]
    for c in comps:
        c["amount"] = round(c["amount"], 2)
        c["payer"] = "you" if c["key"] in pays else "supplier"
    return {"components": comps, "goods": goods, "duty_rate": duty_rate, "customs_value": customs_value,
            "basis": basis, "vat": round(vat, 2), "vat_rate": vat_rate, "fees_detail": fees, "freight_unit": mf}


def simulate_route(ctx, route: Route, comps: dict, n: int, seed: int, base_logistics: float) -> dict:
    s = ctx.shipment
    rng = random.Random(seed)
    rr = route_risks(ctx, route)
    fr = ctx.risks.get("freight")
    trend = (fr.data or {}).get("rate_trend_pct", {"low": 0, "likely": 0, "high": 0}) if fr else {"low": 0, "likely": 0, "high": 0}
    sup = ctx.risks.get("supplier")
    gchg = (sup.data or {}).get("goods_cost_change_pct", {"low": 0, "likely": 0, "high": 0}) if sup else {"low": 0, "likely": 0, "high": 0}
    tar = ctx.risks.get("tariff")
    you = {c["key"]: c["amount"] for c in comps["components"] if c["payer"] == "you"}
    freight_you = you.get("freight", 0.0)
    local_you = sum(v for k, v in you.items() if k in ("origin", "destination", "origin_inland", "dest_inland"))
    other_you = sum(v for k, v in you.items() if k in ("insurance", "fees", "brokerage", "seller_delta"))
    duty_you = you.get("duty", 0.0)
    goods = comps["goods"]
    units = (ctx.plan.get("containers") or {}).get("count", 1) if route.mode in ("ocean", "rail") and s.mode != "ocean_lcl" else 1
    base_t = route.base_transit_days
    spread = {"ocean": (0.93, 1.15), "air": (0.85, 1.35), "rail": (0.9, 1.25), "road": (0.9, 1.3)}[route.mode]

    days, costs, logi = [], [], []
    contrib_delay = {k: 0.0 for k in rr}
    contrib_cost = {k: 0.0 for k in rr}
    contrib_delay["tariff"] = 0.0
    contrib_cost["tariff"] = 0.0
    contrib_cost["freight_rate"] = 0.0
    contrib_cost["goods_price"] = 0.0
    for _ in range(n):
        t = tri(rng, base_t * spread[0], base_t, base_t * spread[1])
        delays = []
        cost_mult = 0.0
        extra = 0.0
        for cat, (p, d, k) in rr.items():
            if rng.random() < p:
                dd = tri(rng, *d)
                kk = tri(rng, *k)
                delays.append(dd)
                cost_mult += kk / 100.0
                contrib_delay[cat] += dd
                c_add = (freight_you + local_you) * kk / 100.0
                if cat == "port" and route.mode == "ocean":
                    c_add += dd * DEMURRAGE_PER_UNIT_DAY * units * (0.3 if s.mode == "ocean_lcl" else 1)
                    extra += dd * DEMURRAGE_PER_UNIT_DAY * units * (0.3 if s.mode == "ocean_lcl" else 1)
                contrib_cost[cat] += c_add
        delays.sort(reverse=True)
        delay = (delays[0] + 0.5 * sum(delays[1:])) if delays else 0.0
        total_days = t + delay
        rate_chg = 0.0 if "freight" in s.locked else tri(rng, trend["low"], trend["likely"], trend["high"]) / 100.0
        f_cost = freight_you * (1 + rate_chg)
        contrib_cost["freight_rate"] += freight_you * rate_chg
        logistics = (f_cost + local_you) * (1 + cost_mult) + other_you + extra
        g_chg = 0.0 if "goods" in s.locked else tri(rng, gchg["low"], gchg["likely"], gchg["high"]) / 100.0
        g_cost = goods * (1 + g_chg)
        contrib_cost["goods_price"] += goods * g_chg
        duty = duty_you * (g_cost / goods if goods else 1)
        if tar and "duty" not in s.locked and "duty" in costing.INCOTERM_PAYS[s.incoterm]:
            if rng.random() < tar.likelihood:
                pp = tri(rng, tar.cost_impact_pct.low, tar.cost_impact_pct.likely, tar.cost_impact_pct.high)
                add = comps["customs_value"] * pp / 100.0
                duty += add
                contrib_cost["tariff"] += add
        days.append(total_days)
        logi.append(logistics)
        costs.append(g_cost + logistics + duty)

    days.sort(); costs.sort(); logi.sort()
    ship = s.ship_date
    arr = lambda d: (ship + timedelta(days=round(d))).isoformat()  # noqa: E731
    on_time = None
    if s.need_by:
        limit = (s.need_by - ship).days
        on_time = sum(1 for d in days if d <= limit) / n
    # histogram
    lo, hi = math.floor(days[0]), math.ceil(days[-1])
    width = max(1, round((hi - lo) / 24))
    bins = list(range(lo, hi + width, width))
    hist = [0] * (len(bins) - 1 or 1)
    for d in days:
        i = min(len(hist) - 1, max(0, int((d - lo) // width)))
        hist[i] += 1
    base_landed = goods + sum(you.values())
    return {
        "transit_days": {"base": round(base_t, 1), "p10": round(pct(days, .1), 1), "p50": round(pct(days, .5), 1), "p90": round(pct(days, .9), 1)},
        "arrival": {"base": arr(base_t), "p10": arr(pct(days, .1)), "p50": arr(pct(days, .5)), "p90": arr(pct(days, .9))},
        "extra_delay_days": {"p50": round(max(0, pct(days, .5) - base_t), 1), "p90": round(max(0, pct(days, .9) - base_t), 1),
                             "mean": round(max(0, sum(days) / n - base_t), 1)},
        "landed_cost": {"baseline": round(base_landed), "p10": round(pct(costs, .1)), "p50": round(pct(costs, .5)), "p90": round(pct(costs, .9)),
                        "mean": round(sum(costs) / n)},
        "logistics_cost": {"baseline": round(base_logistics), "p50": round(pct(logi, .5)), "p90": round(pct(logi, .9))},
        "on_time_probability": None if on_time is None else round(on_time, 3),
        "histogram": {"bins": bins[:len(hist)], "width": width, "counts": hist},
        "contributions": {"delay_days": {k: round(v / n, 2) for k, v in contrib_delay.items()},
                          "cost_usd": {k: round(v / n) for k, v in contrib_cost.items()}},
        "risk_inputs": {k: {"likelihood": round(v[0], 3), "delay": v[1], "cost_pct": v[2]} for k, v in rr.items()},
    }


def port_options(ctx, unit_rate, unit) -> list[dict]:
    from .agents.foundation import candidate_dest_ports
    s = ctx.shipment
    if not s.mode.startswith("ocean") or not ctx.origin or not ctx.origin.port or not ctx.primary or ctx.primary.mode != "ocean":
        return []
    pdata = ((ctx.risks.get("port") or None) and ctx.risks["port"].data.get("ports")) or {}
    units = (ctx.plan.get("containers") or {}).get("count", 1) if s.mode == "ocean_fcl" else 0.3
    out = []
    for code in candidate_dest_ports(ctx):
        r = routing.ocean_route(ctx.origin.port, code, lcl=s.mode == "ocean_lcl")
        if not r:
            continue
        factor = (r.distance_km / ctx.primary.distance_km) ** 0.6 if ctx.primary.distance_km else 1
        mf = costing.main_freight(ctx, ctx.primary, unit_rate, unit)["amount"] * factor
        p = geo.PORTS[code]
        inland = 0.0
        if ctx.dest.lat is not None:
            km = routing.haversine_km((ctx.dest.lat, ctx.dest.lon), (p["lat"], p["lon"])) * 1.25
            inland = 0 if km < 40 else km
        dray = inland * tables.DRAYAGE_PER_KM * units
        cong = pdata.get(code) or {"congestion": tables.PORT_CONGESTION_PRIOR.get(code, tables.DEFAULT_CONGESTION),
                                    "wait_days": None, "dwell_days": None, "note": "Reference profile"}
        wait = cong.get("wait_days")
        wait = wait if wait is not None else round(cong["congestion"] / 18, 1)
        days = r.port_to_port_days + inland / 500 + wait
        out.append({"code": code, "name": p["name"], "country": p["country"], "lat": p["lat"], "lon": p["lon"],
                    "freight_usd": round(mf), "inland_km": round(inland), "inland_usd": round(dray),
                    "total_usd": round(mf + dray), "congestion": cong["congestion"], "wait_days": wait,
                    "dwell_days": cong.get("dwell_days"), "note": cong.get("note", ""), "port_to_door_days": round(days, 1),
                    "chokepoints": r.chokepoints, "primary": code == ctx.dest.port})
    if out:
        daily = max(50.0, s.value_usd * 0.0008)  # inventory carrying cost per day
        for o in out:
            o["score"] = o["total_usd"] + o["port_to_door_days"] * daily + o["congestion"] * daily * 0.05
        best = min(out, key=lambda o: o["score"])
        for o in out:
            o["best"] = o is best
    return out


def build_forecast(ctx, n: int = 5000, seed: int = 7) -> dict:
    s = ctx.shipment
    fr = ctx.risks.get("freight")
    unit = (fr.data or {}).get("unit") if fr else None
    live_rate = (fr.data or {}).get("current_rate_usd") if fr else None
    primary = ctx.primary
    base = costing.baseline_rate(ctx, primary)
    unit_rate = live_rate or base["rate"]
    rate_source = "live" if live_rate else "reference"

    routes_out = []
    prim_comps = None
    hazmat = bool(ctx.classification.get("hazmat"))
    for i, r in enumerate(ctx.routes[:5]):
        same_mode = r.mode == primary.mode
        alt_factor = (r.distance_km / primary.distance_km) ** 0.6 if same_mode and r is not primary and primary.distance_km else 1.0
        comps = cost_components(ctx, r, unit_rate if same_mode else None, unit if same_mode else None, alt_factor)
        if prim_comps is None:
            prim_comps = comps
        else:
            # Under C/D Incoterms the seller pays the main leg; switching route/mode changes the seller's
            # cost, which in practice is passed through to the buyer. Show that delta as your cost.
            seller = lambda cs: sum(c["amount"] for c in cs["components"] if c["payer"] == "supplier" and c["key"] != "origin_inland")  # noqa: E731
            delta = seller(comps) - seller(prim_comps)
            if abs(delta) > 1 and s.incoterm not in ("EXW", "FCA", "FOB"):
                comps["components"].append({"key": "seller_delta", "label": "Change in seller-paid freight (passed through to you)",
                                            "amount": round(delta, 2), "payer": "you"})
        notes = []
        if hazmat and r.mode == "rail":
            notes.append("Many China-Europe rail operators restrict lithium batteries and other dangerous goods; confirm acceptance.")
        if hazmat and r.mode == "air":
            notes.append("Dangerous goods by air need IATA DGR packing; lithium-ion batteries (UN3480) fly cargo-aircraft-only at <=30% charge.")
        if notes:
            r.note = " ".join(filter(None, [r.note, *notes]))
        base_log = sum(c["amount"] for c in comps["components"] if c["payer"] == "you" and c["key"] not in ("duty",))
        sim = simulate_route(ctx, r, comps, n if i == 0 else max(1000, n // 3), seed + i, base_log)
        routes_out.append({"route": r.to_dict(), "costs": comps, "sim": sim})

    # recommendation: expected landed cost + inventory carrying + lateness penalty
    daily = max(50.0, s.value_usd * 0.0008)
    for ro in routes_out:
        sim = ro["sim"]
        score = sim["landed_cost"]["mean"] + sim["transit_days"]["p50"] * daily
        if s.need_by and sim["on_time_probability"] is not None:
            score += (1 - sim["on_time_probability"]) * max(2000.0, s.value_usd * 0.15)
        if hazmat and ro["route"]["mode"] == "rail":
            score *= 1.5  # don't recommend a mode that may refuse the cargo
        ro["score"] = round(score)
    best = min(routes_out, key=lambda r: r["score"]) if routes_out else None
    for ro in routes_out:
        ro["recommended"] = ro is best

    # overall risk score
    cats = {k: v.score for k, v in ctx.risks.items()}
    if cats:
        wmean = sum(cats[k] * CATEGORY_WEIGHTS.get(k, 0.1) for k in cats) / sum(CATEGORY_WEIGHTS.get(k, 0.1) for k in cats)
        overall = round(0.55 * wmean + 0.45 * max(cats.values()))
    else:
        overall = 0
    label = "High risk" if overall >= 65 else "Moderate risk" if overall >= 45 else "Low risk"

    prim = routes_out[0]["sim"] if routes_out else None
    headline = {}
    if prim:
        b = prim["landed_cost"]["baseline"] or 1
        lb = prim["logistics_cost"]["baseline"] or 1
        headline = {
            "landed_cost_increase_pct": round((prim["landed_cost"]["p50"] - b) / b * 100, 1),
            "landed_cost_increase_p90_pct": round((prim["landed_cost"]["p90"] - b) / b * 100, 1),
            "logistics_cost_increase_pct": round((prim["logistics_cost"]["p50"] - lb) / lb * 100, 1),
            "delay_days_p50": prim["extra_delay_days"]["p50"], "delay_days_p90": prim["extra_delay_days"]["p90"],
            "arrival_p50": prim["arrival"]["p50"], "arrival_p90": prim["arrival"]["p90"],
            "on_time_probability": prim["on_time_probability"],
        }
    return {
        "overall_risk": overall, "risk_label": label, "category_scores": cats,
        "rate": {"unit": unit or base["unit"], "unit_rate": unit_rate, "source": rate_source,
                 "baseline": base["rate"], "basis": (fr.data or {}).get("rate_basis") if fr else base["basis"]},
        "routes": routes_out, "port_options": port_options(ctx, unit_rate, unit or base["unit"]),
        "headline": headline, "simulations": n,
    }
