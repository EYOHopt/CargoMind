"""Stage-1 agents: Product & Classification (Claude) and Route Planner (engine)."""
from __future__ import annotations

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from ..reference import geo, routing, tables
from .base import Agent, Context


# ------------------------------------------------------------------ classification
class MaterialOut(BaseModel):
    name: str
    share_pct: float = Field(description="Approximate share of product cost, 0-100.")


class ClassificationOut(BaseModel):
    hs_code: str = Field(description="Most likely 6-digit HS code, formatted like 9401.80; add national digits only if confident.")
    hs_description: str
    hs_confidence: Literal["low", "medium", "high"]
    alternative_hs_codes: list[str] = Field(description="Other plausible headings a broker should rule in/out.")
    materials: list[MaterialOut] = Field(description="3-5 main cost inputs (raw materials, components, labour).")
    density_kg_per_cbm: float = Field(description="Typical packed shipping density in kg per cubic metre.")
    hazmat: bool
    hazmat_class: Optional[str] = Field(description="e.g. 'Class 9 (UN3480)' or null.")
    special_handling: list[str] = Field(description="Packing/handling requirements, e.g. moisture protection.")
    restrictions: list[str] = Field(description="Licences, bans, anti-dumping, forced-labour or dual-use flags relevant to this lane.")
    notes: str


MATERIALS_OFFLINE = [
    (r"plastic|chair|bucket|resin", [("Polypropylene / plastic resin", 70), ("Additives & colourants", 8), ("Labour", 12), ("Packaging", 6), ("Energy & overhead", 4)]),
    (r"furniture|wood|timber|table|cabinet", [("Timber / wood panels", 55), ("Finishes & coatings", 10), ("Hardware & fittings", 10), ("Labour", 18), ("Packaging", 7)]),
    (r"battery|batteries|lithium", [("Cathode materials (lithium, nickel, cobalt, LFP)", 55), ("Copper & aluminium foil", 15), ("Electrolyte & separator", 12), ("Casing & BMS electronics", 12), ("Labour & energy", 6)]),
    (r"cotton|shirt|tee|textile|apparel|garment|hoodie|jeans", [("Cotton yarn / fabric", 50), ("Labour (cut & sew)", 25), ("Dyes & finishing", 12), ("Trims & packaging", 8), ("Energy", 5)]),
    (r"steel|iron|metal|pipe|bolt", [("Steel", 70), ("Energy", 12), ("Labour", 10), ("Coatings", 8)]),
    (r"electronic|phone|laptop|charger|device|appliance", [("Semiconductors & ICs", 40), ("Displays / passives", 20), ("Plastics & metals", 15), ("Assembly labour", 15), ("Packaging", 10)]),
    (r"solar|panel", [("Polysilicon cells", 50), ("Glass & aluminium frame", 25), ("Encapsulant & backsheet", 10), ("Labour & energy", 15)]),
    (r"coffee|cocoa|cashew|rice|grain|nut|sugar", [("Agricultural commodity", 80), ("Processing", 8), ("Packaging (jute/PP bags)", 5), ("Inland logistics", 7)]),
]


def offline_classification(product: str, dest_cc: str | None, handling: str) -> dict:
    p = product.lower()
    hs = tables.hs_guess(product, dest_cc)
    mats = [("Raw materials", 55), ("Components", 20), ("Labour", 15), ("Packaging", 6), ("Overhead", 4)]
    for pat, m in MATERIALS_OFFLINE:
        if re.search(pat, p):
            mats = m
            break
    hazmat = bool(re.search(r"lithium|battery|batteries|aerosol|paint|solvent|perfume|chemical", p)) or handling == "hazardous"
    hclass = "Class 9 (UN3480/UN3481)" if re.search(r"lithium|battery|batteries", p) else ("Hazardous - confirm UN number" if hazmat else None)
    return {
        "hs_code": hs["hs_code"], "hs_description": hs["description"] or "Needs classification by a customs broker",
        "hs_confidence": "medium" if hs["matched"] else "low", "alternative_hs_codes": [],
        "materials": [{"name": n, "share_pct": s} for n, s in mats],
        "density_kg_per_cbm": tables.estimate_density(product), "hazmat": hazmat, "hazmat_class": hclass,
        "special_handling": (["Dangerous-goods packaging and labelling", "Declare to carrier at booking"] if hazmat else []),
        "restrictions": [], "notes": "Reference classification (keyword match). Confirm the HS code with a broker.",
        "live": False,
    }


class ClassificationAgent(Agent):
    key = "classification"
    name = "Product & Classification Agent"
    kind = "claude"
    description = "HS code, material composition, density, hazmat and restrictions"

    async def run(self, ctx: Context) -> str:
        s = ctx.shipment
        dest_cc = ctx.dest.country if ctx.dest else None
        if ctx.llm:
            out, _ = await ctx.llm.structured(
                ClassificationOut, model=ctx.llm.s.model, usage=ctx.usage, sources=ctx.sources, agent=self.key,
                system=ctx.system("Role: customs classification and product specialist."),
                prompt=(f"Classify this product for import and describe its make-up.\n\n{ctx.brief()}\n\n"
                        f"Destination country: {ctx.dest.country_name if ctx.dest else s.destination}. "
                        "Flag anything that changes how it must be shipped or cleared."),
                max_tokens=3000)
            data = out.model_dump()
            data["live"] = True
        else:
            data = offline_classification(s.product, dest_cc, s.handling)
        ctx.classification = data
        _volume_plan(ctx)
        hz = " · hazmat " + (data.get("hazmat_class") or "") if data.get("hazmat") else ""
        return f"HS {data.get('hs_code') or 'n/a'} · {data.get('hs_description', '')[:60]}{hz}"


def _volume_plan(ctx: Context):
    s = ctx.shipment
    dens = ctx.classification.get("density_kg_per_cbm") or tables.estimate_density(s.product)
    dens = max(20.0, min(3000.0, float(dens)))
    cbm = s.volume_cbm or round(s.weight_kg / dens, 1)
    plan = {"cbm": cbm, "cbm_estimated": s.volume_cbm is None, "density": dens}
    if s.mode == "ocean_fcl" or s.mode == "rail":
        plan["containers"] = tables.plan_containers(s.weight_kg, cbm, None if s.container == "auto" else s.container)
    if s.mode == "ocean_lcl" and cbm > 15:
        ctx.warnings.append(f"At ~{cbm:.0f} CBM, a full container (FCL) is usually cheaper than LCL.")
    if s.mode == "road":
        plan["trucks"] = max(1, int(-(-max(s.weight_kg / 24000, cbm / 80) // 1)))
    plan["chargeable_kg_air"] = round(max(s.weight_kg, cbm * 167))
    ctx.plan = plan


# ------------------------------------------------------------------ route planner
class RouteAgent(Agent):
    key = "route"
    name = "Route Planner"
    kind = "engine"
    description = "Resolves locations, gateway ports, sea lanes, chokepoints and alternatives"

    async def run(self, ctx: Context) -> str:
        r = ctx.routes
        if not r or not r[0].feasible:
            return "No feasible route for the selected mode"
        p = r[0]
        alt = f" · {len(r) - 1} alternatives" if len(r) > 1 else ""
        via = f" via {', '.join(geo.CHOKEPOINTS[c]['name'] for c in p.chokepoints[:3])}" if p.chokepoints else ""
        return f"{p.distance_km / 1.852:,.0f} nm · ~{p.base_transit_days:.0f} days door-to-door{via}{alt}"


def resolve_locations(ctx: Context, hints: dict | None = None):
    """Runs before the pipeline so every agent sees resolved places & routes."""
    hints = hints or {}
    s = ctx.shipment
    ctx.origin = routing.resolve_place(s.origin, hints.get("origin"))
    ctx.dest = routing.resolve_place(s.destination, hints.get("destination"))
    for label, p in (("origin", ctx.origin), ("destination", ctx.dest)):
        if not p.resolved:
            ctx.warnings.append(f"Could not pinpoint the {label} '{p.query}'. Add a city and country for accurate routing.")
    if ctx.origin.lat is not None and ctx.dest.lat is not None:
        ctx.routes = routing.all_routes(ctx.origin, ctx.dest, s.mode)
        want = {"ocean_fcl": "ocean", "ocean_lcl": "ocean"}.get(s.mode, s.mode)
        if ctx.routes and (ctx.routes[0].mode != want or not ctx.routes[0].feasible):
            reason = next((r.note for r in ctx.routes if r.mode == want and r.note), "")
            ctx.warnings.append(f"{s.mode.replace('_', ' ').title()} is not practical for this lane. {reason} "
                                f"Showing {ctx.routes[0].name} instead.")
        ctx.routes = [r for r in ctx.routes if r.feasible]


def candidate_dest_ports(ctx: Context, n: int = 4) -> list[str]:
    """Alternative discharge ports: same country, nearest to the final destination."""
    d = ctx.dest
    if not d or not d.country or d.lat is None:
        return [d.port] if d and d.port else []
    cands = [c for c, p in geo.PORTS.items() if p["country"] == d.country]
    cands.sort(key=lambda c: routing.haversine_km((d.lat, d.lon), (geo.PORTS[c]["lat"], geo.PORTS[c]["lon"])))
    out = [d.port] if d.port else []
    for c in cands:
        if c not in out:
            out.append(c)
    if len(out) < n:  # neighbouring-country gateways (e.g. Antwerp/Hamburg for a Dutch consignee)
        land = geo.COUNTRIES.get(d.country, ("", "", ""))[1]
        near = sorted(
            (c for c, p in geo.PORTS.items()
             if c not in out and geo.COUNTRIES.get(p["country"], ("", "", ""))[1] == land),
            key=lambda c: routing.haversine_km((d.lat, d.lon), (geo.PORTS[c]["lat"], geo.PORTS[c]["lon"])))
        for c in near:
            if routing.haversine_km((d.lat, d.lon), (geo.PORTS[c]["lat"], geo.PORTS[c]["lon"])) > 900:
                break
            out.append(c)
            if len(out) >= n:
                break
    return out[:n]
