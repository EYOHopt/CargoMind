"""Deterministic freight & landed-cost building blocks."""
from __future__ import annotations

from .reference import geo, tables
from .reference.routing import Route

FEU_FACTOR = {k: v["cost"] for k, v in tables.EQUIPMENT.items()}


def freight_unit(mode: str) -> str:
    return {"ocean_fcl": "per_feu", "rail": "per_feu", "ocean_lcl": "per_cbm", "air": "per_kg", "road": "per_truck"}[mode]


def baseline_rate(ctx, route: Route | None = None) -> dict:
    """Reference freight rate for the primary mode on this lane."""
    s = ctx.shipment
    route = route or ctx.primary
    o, d = ctx.origin, ctx.dest
    o_reg = tables.trade_region(o.country if o else None, o.port if o else None)
    d_reg = tables.trade_region(d.country if d else None, d.port if d else None)
    mode = route.mode if route else "ocean"
    nm = (route.distance_km / 1.852) if route else 5000
    if mode == "ocean":
        feu, basis = tables.feu_baseline(o_reg, d_reg, nm)
        if s.mode == "ocean_lcl":
            return {"unit": "per_cbm", "rate": tables.lcl_rate_per_cbm(feu), "basis": f"derived from a ${feu:,} per-40ft lane baseline", "feu": feu}
        rn = tables.REGION_NAMES
        return {"unit": "per_feu", "rate": feu, "basis": f"{rn.get(o_reg, o_reg)} to {rn.get(d_reg, d_reg)} lane baseline", "feu": feu}
    if mode == "air":
        r = tables.air_rate_per_kg(route.distance_km)
        return {"unit": "per_kg", "rate": r, "basis": "Reference air rate by distance"}
    if mode == "rail":
        if "CN" in {o.country, d.country}:
            return {"unit": "per_feu", "rate": tables.RAIL_FEU["CN-EU"], "basis": "Reference China-Europe rail FEU"}
        return {"unit": "per_feu", "rate": round(400 + route.distance_km * 1.1), "basis": "Reference rail by distance"}
    if mode == "road":
        return {"unit": "per_truck", "rate": round(250 + route.distance_km * tables.ROAD_PER_KM_FTL), "basis": "Reference FTL by distance"}
    return {"unit": "per_feu", "rate": 3000, "basis": "default"}


def main_freight(ctx, route: Route, unit_rate: float | None = None, unit: str | None = None) -> dict:
    """Main-leg freight for the shipment on a route, from a unit rate."""
    s, plan = ctx.shipment, ctx.plan
    base = baseline_rate(ctx, route)
    if unit_rate is None or unit != base["unit"]:
        unit_rate, unit = base["rate"], base["unit"]
    cbm = plan.get("cbm", 1.0)
    if route.mode == "ocean" and s.mode != "ocean_lcl":
        c = plan.get("containers") or tables.plan_containers(s.weight_kg, cbm)
        amt = unit_rate * FEU_FACTOR.get(c["type"], 1.0) * c["count"]
        qty = f"{c['count']} x {c['label']}"
    elif route.mode == "ocean":
        wm = max(cbm, s.weight_kg / 1000.0)
        amt = unit_rate * max(1.0, wm)
        qty = f"{wm:,.1f} W/M (CBM or tonne)"
    elif route.mode == "air":
        ch = plan.get("chargeable_kg_air", s.weight_kg)
        amt = unit_rate * ch
        qty = f"{ch:,} kg chargeable"
    elif route.mode == "rail":
        c = plan.get("containers") or tables.plan_containers(s.weight_kg, cbm)
        amt = unit_rate * FEU_FACTOR.get(c["type"], 1.0) * c["count"]
        qty = f"{c['count']} x {c['label']}"
    else:
        trucks = plan.get("trucks") or max(1, int(-(-max(s.weight_kg / 24000, cbm / 80) // 1)))
        amt = unit_rate * trucks
        qty = f"{trucks} truck(s)"
    return {"amount": round(amt, 2), "unit_rate": unit_rate, "unit": unit, "quantity": qty}


def local_charges(ctx, route: Route) -> dict:
    s, plan = ctx.shipment, ctx.plan
    from .reference.routing import inland_km
    if route.mode == "ocean":
        if s.mode == "ocean_lcl":
            cbm = max(1.0, plan.get("cbm", 1.0))
            o = tables.LOCAL_CHARGES_LCL_PER_CBM["origin"] * cbm + 60
            d = tables.LOCAL_CHARGES_LCL_PER_CBM["destination"] * cbm + 90
            units = 1
        else:
            c = plan.get("containers") or tables.plan_containers(s.weight_kg, plan.get("cbm", 1))
            units = c["count"]
            o = tables.LOCAL_CHARGES_FEU["origin"] * units
            d = tables.LOCAL_CHARGES_FEU["destination"] * units
        o_inland = inland_km(ctx.origin) * tables.DRAYAGE_PER_KM * (units if s.mode != "ocean_lcl" else 0.3)
        d_inland = inland_km(ctx.dest) * tables.DRAYAGE_PER_KM * (units if s.mode != "ocean_lcl" else 0.3)
        # West African ports carry notably higher terminal/clearing costs
        if ctx.dest and ctx.dest.country in ("NG", "GH", "CM", "CI", "TG", "BJ"):
            d *= 1.8
        return {"origin": round(o), "destination": round(d), "origin_inland": round(o_inland), "dest_inland": round(d_inland)}
    if route.mode == "air":
        ch = plan.get("chargeable_kg_air", s.weight_kg)
        return {"origin": round(80 + 0.15 * ch), "destination": round(120 + 0.2 * ch), "origin_inland": round(min(1500, 0.05 * ch + 80)), "dest_inland": round(min(1500, 0.06 * ch + 100))}
    if route.mode == "rail":
        c = plan.get("containers") or tables.plan_containers(s.weight_kg, plan.get("cbm", 1))
        return {"origin": 350 * c["count"], "destination": 450 * c["count"], "origin_inland": 300 * c["count"], "dest_inland": 400 * c["count"]}
    return {"origin": 0, "destination": 0, "origin_inland": 0, "dest_inland": 0}


INCOTERM_PAYS = {
    # which cost groups the *buyer* (our user) pays
    "EXW": {"origin_inland", "origin", "freight", "insurance", "destination", "dest_inland", "duty", "fees", "brokerage"},
    "FCA": {"origin", "freight", "insurance", "destination", "dest_inland", "duty", "fees", "brokerage"},
    "FOB": {"freight", "insurance", "destination", "dest_inland", "duty", "fees", "brokerage"},
    "CFR": {"insurance", "destination", "dest_inland", "duty", "fees", "brokerage"},
    "CIF": {"destination", "dest_inland", "duty", "fees", "brokerage"},
    "DAP": {"duty", "fees", "brokerage"},
    "DDP": set(),
}


def duty_basis(dest_cc: str | None) -> str:
    return "FOB" if dest_cc in ("US", "CA", "AU", "NZ") else "CIF"


def fees(dest_cc: str | None, customs_value: float, mode: str) -> list[dict]:
    out = []
    if dest_cc == "US":
        mpf = min(tables.US_MPF["max"], max(tables.US_MPF["min"], customs_value * tables.US_MPF["rate"]))
        out.append({"name": "US Merchandise Processing Fee (0.3464%)", "amount": round(mpf, 2)})
        if mode in ("ocean_fcl", "ocean_lcl"):
            out.append({"name": "US Harbor Maintenance Fee (0.125%)", "amount": round(customs_value * tables.US_HMF, 2)})
    if dest_cc == "NG":
        out.append({"name": "ECOWAS levy (0.5%) + CISS (1%)", "amount": round(customs_value * 0.015, 2)})
    return out
