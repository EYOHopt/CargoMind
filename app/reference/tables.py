"""Reference tables used as baselines and as the offline fallback.

Everything here is deliberately labelled as a *reference estimate*. When a
Claude API key is configured the agents research current values on the web
and override these numbers, citing their sources.
"""
from __future__ import annotations

from . import geo

# --------------------------------------------------------------------------
# Equipment
# --------------------------------------------------------------------------
EQUIPMENT = {
    "20ft": {"label": "20ft container", "cbm": 28.0, "max_kg": 25000, "teu": 1.0, "cost": 0.62},
    "40ft": {"label": "40ft container", "cbm": 58.0, "max_kg": 26500, "teu": 2.0, "cost": 1.0},
    "40hc": {"label": "40ft high cube", "cbm": 68.0, "max_kg": 26500, "teu": 2.0, "cost": 1.04},
}

# Typical shipped density (kg per CBM, packed) by product family.
DENSITY = [
    (r"chair|stool|furniture|sofa|table|cabinet|mattress", 75),
    (r"plastic|bucket|toy|bottle|container|crate", 110),
    (r"t-?shirt|shirt|apparel|garment|clothing|textile|cotton|fabric|hoodie|jeans|dress", 230),
    (r"shoe|footwear|sneaker", 180),
    (r"battery|batteries|lithium", 700),
    (r"steel|iron|metal|aluminium|aluminum|copper|pipe|wire|bolt|screw|tile|ceramic|stone|marble", 900),
    (r"rice|grain|wheat|sugar|flour|bean|cocoa|coffee|nut|cashew|sesame", 650),
    (r"fruit|vegetable|banana|avocado|mango|produce|frozen|meat|fish|seafood|chicken", 450),
    (r"electronic|phone|laptop|tv|television|monitor|computer|device|appliance|charger", 200),
    (r"solar|panel|module", 280),
    (r"tyre|tire", 250),
    (r"paper|carton|cardboard|book", 450),
    (r"chemical|paint|resin|oil|liquid|beverage|wine|juice|water", 850),
    (r"cosmetic|shampoo|soap|detergent", 500),
    (r"machine|machinery|equipment|engine|pump|generator|motor", 350),
]
DEFAULT_DENSITY = 250


def estimate_density(product: str) -> int:
    import re
    p = (product or "").lower()
    for pat, d in DENSITY:
        if re.search(pat, p):
            return d
    return DEFAULT_DENSITY


def plan_containers(weight_kg: float, cbm: float, preferred: str | None = None) -> dict:
    """Pick container type/count for FCL. Returns counts and utilisation."""
    best = None
    for key in (["40hc", "40ft", "20ft"] if not preferred else [preferred]):
        e = EQUIPMENT[key]
        n_vol = cbm / (e["cbm"] * 0.9)
        n_wt = weight_kg / e["max_kg"]
        n = max(1, int(-(-max(n_vol, n_wt) // 1)))
        util_v = cbm / (n * e["cbm"])
        util_w = weight_kg / (n * e["max_kg"])
        cand = {"type": key, "label": e["label"], "count": n, "teu": n * e["teu"],
                "volume_util": round(min(1.0, util_v), 2), "weight_util": round(min(1.0, util_w), 2),
                "limited_by": "weight" if n_wt > n_vol else "volume"}
        # cheapest freight wins (relative FEU cost x count); ties prefer fewer boxes
        score = n * e["cost"] + n * 0.001
        if best is None or score < best[0]:
            best = (score, cand)
    return best[1]


# --------------------------------------------------------------------------
# Freight baselines (USD). Coarse lane matrix by trade region, FEU all-in
# ocean rate (base + typical surcharges, excluding origin/destination local
# charges). These are planning baselines only.
# --------------------------------------------------------------------------
FEU_BASELINE: dict[tuple[str, str], int] = {
    ("ASIA", "NA_W"): 2600, ("ASIA", "NA_E"): 3700, ("ASIA", "EUR"): 3300, ("ASIA", "MED"): 3500,
    ("ASIA", "WAF"): 4300, ("ASIA", "EAF"): 2900, ("ASIA", "SAF"): 2700, ("ASIA", "ME"): 1600,
    ("ASIA", "SASIA"): 1200, ("ASIA", "ASIA"): 800, ("ASIA", "LATAM"): 3600, ("ASIA", "OCE"): 1900,
    ("SASIA", "NA_E"): 3600, ("SASIA", "NA_W"): 3300, ("SASIA", "EUR"): 2700, ("SASIA", "MED"): 2600,
    ("SASIA", "ME"): 900, ("SASIA", "ASIA"): 900, ("SASIA", "WAF"): 3400, ("SASIA", "EAF"): 1800,
    ("SASIA", "OCE"): 2100, ("SASIA", "SASIA"): 700,
    ("EUR", "NA_E"): 2200, ("EUR", "NA_W"): 3100, ("EUR", "ASIA"): 1000, ("EUR", "SASIA"): 1400,
    ("EUR", "WAF"): 2400, ("EUR", "ME"): 1700, ("EUR", "EUR"): 900, ("EUR", "MED"): 1000,
    ("EUR", "LATAM"): 2100, ("EUR", "EAF"): 2600, ("EUR", "SAF"): 2300, ("EUR", "OCE"): 2900,
    ("MED", "NA_E"): 2300, ("MED", "EUR"): 1000, ("MED", "MED"): 800, ("MED", "WAF"): 2200,
    ("NA_E", "EUR"): 1300, ("NA_E", "MED"): 1500, ("NA_E", "ASIA"): 1200, ("NA_E", "LATAM"): 1700,
    ("NA_E", "WAF"): 3200, ("NA_W", "ASIA"): 900, ("NA_W", "OCE"): 2200, ("NA_W", "LATAM"): 2000,
    ("LATAM", "NA_E"): 1800, ("LATAM", "EUR"): 2000, ("LATAM", "ASIA"): 1500,
    ("OCE", "ASIA"): 900, ("WAF", "EUR"): 1500, ("WAF", "ASIA"): 1000, ("ME", "ASIA"): 900, ("ME", "EUR"): 1600,
}


def trade_region(cc: str | None, port: str | None = None) -> str:
    if not cc:
        return "OTHER"
    r = geo.COUNTRIES.get(cc, ("", "", "OTHER"))[2]
    if r == "NA":
        if port and geo.PORTS.get(port, {}).get("lon", 0) < -100:
            return "NA_W"
        return "NA_E"
    return r


REGION_NAMES = {"ASIA": "East & South-East Asia", "SASIA": "South Asia", "ME": "Middle East", "EUR": "North Europe",
                "MED": "Mediterranean", "WAF": "West Africa", "EAF": "East Africa", "SAF": "Southern Africa",
                "NA_W": "North America West Coast", "NA_E": "North America East/Gulf", "LATAM": "Latin America",
                "OCE": "Oceania", "OTHER": "other"}


def feu_baseline(o_region: str, d_region: str, distance_nm: float) -> tuple[int, str]:
    for k in [(o_region, d_region), (o_region.split("_")[0], d_region), (o_region, d_region.split("_")[0])]:
        if k in FEU_BASELINE:
            return FEU_BASELINE[k], "lane table"
    # distance-based fallback
    return int(max(900, 500 + 0.33 * distance_nm)), "distance formula"


def lcl_rate_per_cbm(feu: float) -> float:
    return round(feu / 26.0 * 1.45 + 30, 0)


def air_rate_per_kg(distance_km: float) -> float:
    return round(1.8 + distance_km * 0.00032, 2)


RAIL_FEU = {"CN-EU": 7200}
ROAD_PER_KM_FTL = 1.9          # 24t / ~80 CBM truck
LOCAL_CHARGES_FEU = {"origin": 420, "destination": 560}     # THC, docs, seal, etc.
LOCAL_CHARGES_LCL_PER_CBM = {"origin": 28, "destination": 45}
DRAYAGE_PER_KM = 2.4           # per container, port <-> inland city
CUSTOMS_BROKERAGE = 275        # per entry, typical SME rate
INSURANCE_RATE = 0.0035        # of (goods + freight) * 110%

# --------------------------------------------------------------------------
# Import taxes & fees (planning-level; agent verifies). VAT/GST is shown
# separately because VAT-registered importers usually recover it.
# --------------------------------------------------------------------------
IMPORT_VAT = {
    "NL": 21, "BE": 21, "DE": 19, "FR": 20, "IT": 22, "ES": 21, "PT": 23, "GR": 24, "PL": 23, "SE": 25,
    "DK": 25, "FI": 25.5, "IE": 23, "AT": 20, "CZ": 21, "HU": 27, "RO": 21, "GB": 20, "NO": 25, "CH": 8.1,
    "AU": 10, "NZ": 15, "CA": 5, "JP": 10, "KR": 10, "CN": 13, "IN": 18, "NG": 7.5, "GH": 15, "KE": 16,
    "ZA": 15, "AE": 5, "SA": 15, "TR": 20, "MX": 16, "BR": 17, "SG": 9, "MY": 10, "TH": 7, "VN": 10, "ID": 12,
    "EG": 14, "MA": 20, "BD": 15, "PK": 18, "PH": 12,
}

US_MPF = {"rate": 0.003464, "min": 33.58, "max": 651.50}   # merchandise processing fee (formal entry)
US_HMF = 0.00125                                          # harbor maintenance fee, ocean only

# Chapter-level MFN planning rates (percent). Very coarse; flagged low-confidence.
HS_KEYWORDS = [
    (r"t-?shirt|tee|tees", "6109.10", "T-shirts, singlets, of cotton, knitted", {"US": 16.5, "EU": 12.0, "GB": 12.0}),
    (r"hoodie|sweatshirt|sweater|jumper|pullover", "6110.20", "Jerseys, pullovers, of cotton, knitted", {"US": 16.5, "EU": 12.0, "GB": 12.0}),
    (r"jeans|trouser|pants", "6203.42", "Men's trousers of cotton", {"US": 16.6, "EU": 12.0, "GB": 12.0}),
    (r"dress|apparel|garment|clothing", "62", "Apparel (not knitted)", {"US": 15.0, "EU": 12.0, "GB": 12.0}),
    (r"lithium|li-ion|battery|batteries", "8507.60", "Lithium-ion accumulators", {"US": 3.4, "EU": 2.7, "GB": 2.7}),
    (r"plastic chair|chair|stool|seat", "9401.80", "Seats (other)", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"furniture|table|cabinet|desk|wardrobe", "9403", "Other furniture", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"shoe|sneaker|footwear", "6404", "Footwear with textile uppers", {"US": 20.0, "EU": 16.9, "GB": 16.0}),
    (r"solar|photovoltaic", "8541.43", "Photovoltaic modules", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"phone|smartphone", "8517.13", "Smartphones", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"laptop|computer", "8471.30", "Portable computers", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"toy", "9503", "Toys", {"US": 0.0, "EU": 4.7, "GB": 4.0}),
    (r"steel|iron", "73", "Articles of iron or steel", {"US": 2.9, "EU": 2.7, "GB": 2.0}),
    (r"ceramic|tile", "6907", "Ceramic tiles", {"US": 8.5, "EU": 5.0, "GB": 6.0}),
    (r"coffee", "0901", "Coffee", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"cocoa", "1801", "Cocoa beans", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"cashew|nut", "0801", "Nuts", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"rice", "1006", "Rice", {"US": 1.4, "EU": 7.7, "GB": 7.7}),
    (r"cosmetic|shampoo|lotion|cream", "3304", "Beauty / skin-care preparations", {"US": 0.0, "EU": 0.0, "GB": 0.0}),
    (r"tyre|tire", "4011", "New pneumatic tyres", {"US": 4.0, "EU": 4.5, "GB": 4.0}),
    (r"bag|handbag|backpack", "4202", "Bags and cases", {"US": 17.6, "EU": 3.7, "GB": 3.0}),
    (r"machine|machinery|pump|engine|generator", "84", "Machinery", {"US": 2.0, "EU": 1.7, "GB": 1.5}),
    (r"electronic|device|appliance|charger|cable", "85", "Electrical equipment", {"US": 2.0, "EU": 2.5, "GB": 2.0}),
    (r"plastic", "3926", "Other articles of plastics", {"US": 5.3, "EU": 6.5, "GB": 6.0}),
]
EU_MEMBERS = {"NL", "BE", "DE", "FR", "IT", "ES", "PT", "GR", "PL", "SE", "DK", "FI", "IE", "AT", "CZ", "HU", "RO"}


def hs_guess(product: str, dest_cc: str | None) -> dict:
    import re
    p = (product or "").lower()
    for pat, hs, desc, rates in HS_KEYWORDS:
        if re.search(pat, p):
            key = "EU" if dest_cc in EU_MEMBERS else dest_cc
            return {"hs_code": hs, "description": desc, "mfn_rate": rates.get(key), "matched": True}
    return {"hs_code": None, "description": None, "mfn_rate": None, "matched": False}


# --------------------------------------------------------------------------
# Seasonal disruption calendar: (months, region predicate, label, delay, prob)
# Used by the offline weather/port agents and as context for live agents.
# --------------------------------------------------------------------------
SEASONAL = [
    {"months": [7, 8, 9, 10], "ports": {"CN", "HK", "TW", "JP", "KR", "PH", "VN"}, "kind": "weather",
     "label": "West Pacific typhoon season", "prob": 0.35, "delay": (1, 3, 6)},
    {"months": [6, 7, 8, 9], "ports": {"IN", "BD", "LK", "PK"}, "kind": "weather",
     "label": "South-west monsoon (port and inland trucking disruption)", "prob": 0.3, "delay": (1, 2, 5)},
    {"months": [8, 9, 10], "ports": {"US", "MX", "JM", "DO", "PA", "CO"}, "kind": "weather", "only_east": True,
     "label": "Atlantic hurricane season peak", "prob": 0.2, "delay": (1, 3, 7)},
    {"months": [11, 12, 1, 2, 3], "ports": {"NL", "BE", "DE", "GB", "FR", "PL", "SE", "DK", "IE"}, "kind": "weather",
     "label": "North Atlantic / North Sea winter storms", "prob": 0.2, "delay": (1, 2, 4)},
    {"months": [12, 1, 2], "ports": {"CN", "KR"}, "kind": "weather", "min_lat": 34.0,
     "label": "Northern China / Korea winter fog and ice", "prob": 0.1, "delay": (1, 1, 3)},
    {"months": [6, 7, 8, 9], "ports": {"NG", "GH", "CI", "TG", "BJ", "CM"}, "kind": "weather",
     "label": "West African rainy season (port access roads)", "prob": 0.25, "delay": (1, 3, 6)},
    {"months": [1, 2], "ports": {"CN", "HK", "TW", "VN", "SG", "MY"}, "kind": "supplier",
     "label": "Lunar New Year factory shutdown (2-4 weeks)", "prob": 0.6, "delay": (3, 7, 14)},
    {"months": [10], "ports": {"CN"}, "kind": "supplier",
     "label": "China Golden Week (1-7 Oct)", "prob": 0.4, "delay": (1, 3, 6)},
    {"months": [8, 9, 10], "ports": {"*"}, "kind": "freight",
     "label": "Transpacific/Asia-Europe peak season (GRIs, rolled bookings)", "prob": 0.4, "delay": (1, 4, 8)},
    {"months": [11, 12], "ports": {"*"}, "kind": "freight",
     "label": "Pre-Lunar-New-Year rush out of Asia", "prob": 0.3, "delay": (1, 3, 7)},
]

# Chokepoint risk priors (prob of material disruption over a voyage, delay days)
CHOKEPOINT_PRIORS = {
    "bab_el_mandeb": {"prob": 0.55, "delay": (7, 12, 18), "cost": (8, 15, 30),
                      "note": "Red Sea security situation; carriers have diverted around the Cape at times since 2024."},
    "suez": {"prob": 0.25, "delay": (2, 7, 14), "cost": (3, 8, 15), "note": "Canal transits, queues and Red Sea knock-on effects."},
    "panama": {"prob": 0.2, "delay": (2, 5, 12), "cost": (2, 5, 10), "note": "Draft/transit restrictions in drought years."},
    "hormuz": {"prob": 0.15, "delay": (2, 5, 15), "cost": (3, 10, 25), "note": "Regional tension and war-risk insurance."},
    "taiwan": {"prob": 0.05, "delay": (1, 3, 10), "cost": (1, 4, 15), "note": "Military exercises can disrupt routing briefly."},
    "malacca": {"prob": 0.05, "delay": (1, 2, 4), "cost": (0, 1, 3), "note": "Congestion and piracy incidents are generally low-impact."},
    "gibraltar": {"prob": 0.02, "delay": (0, 1, 2), "cost": (0, 0, 1), "note": "Rarely disrupted."},
    "dover": {"prob": 0.04, "delay": (0, 1, 3), "cost": (0, 0, 1), "note": "Weather and traffic separation."},
    "cape": {"prob": 0.15, "delay": (1, 2, 5), "cost": (0, 2, 4), "note": "Rough weather off South Africa; bunkering congestion."},
    "danish": {"prob": 0.03, "delay": (0, 1, 2), "cost": (0, 0, 1), "note": "Weather and ice in winter."},
    "bosphorus": {"prob": 0.05, "delay": (0, 1, 3), "cost": (0, 0, 1), "note": "Transit queues."},
}

# Port congestion priors (0-100 typical dwell pressure) for major gateways.
PORT_CONGESTION_PRIOR = {
    "NGAPP": 70, "NGTIN": 65, "NGONN": 55, "GHTEM": 40, "KEMBA": 45, "TZDAR": 55, "CMDLA": 55,
    "USLAX": 30, "USLGB": 30, "USNYC": 30, "USSAV": 35, "USHOU": 30, "USOAK": 25, "USSEA": 25,
    "NLRTM": 40, "BEANR": 40, "DEHAM": 45, "DEBRV": 35, "GBFXT": 35,
    "CNSHA": 25, "CNNGB": 25, "CNYTN": 25, "SGSIN": 35, "BDCGP": 60, "PKKHI": 50, "INNSA": 35,
    "AUSYD": 40, "AUMEL": 35, "BRSSZ": 45, "LKCMB": 40, "AEJEA": 25,
}
DEFAULT_CONGESTION = 35

# --------------------------------------------------------------------------
# Required documents (ported and extended from the original prototype)
# --------------------------------------------------------------------------
BASE_DOCS = [
    {"name": "Commercial invoice", "who": "Exporter", "note": "Itemised goods, values, Incoterms and HS codes.", "link": "https://www.trade.gov/know-your-incoterms"},
    {"name": "Packing list", "who": "Exporter / forwarder", "note": "Carton/pallet breakdown, weights and dimensions.", "link": "https://www.trade.gov/"},
    {"name": "Bill of lading / air waybill", "who": "Carrier", "note": "Contract of carriage and title document (ocean B/L).", "link": "https://iccwbo.org/"},
    {"name": "Certificate of origin", "who": "Chamber of commerce", "note": "Needed for preferential duty or when customs requests proof of origin.", "link": "https://iccwbo.org/"},
]

DEST_DOCS = {
    "US": [
        {"name": "Importer Security Filing (ISF 10+2)", "who": "Importer / broker", "note": "Ocean only: due 24h before loading at origin; late filing risks penalties.", "link": "https://www.cbp.gov/border-security/ports-entry/cargo-security/importer-security-filing-102"},
        {"name": "CBP Form 3461 / 7501 entry", "who": "Customs broker", "note": "Entry for release and entry summary declaring classification, value and duties.", "link": "https://www.cbp.gov/trade"},
        {"name": "Customs bond", "who": "Importer", "note": "Single-transaction or continuous bond guaranteeing duties.", "link": "https://www.cbp.gov/trade/priority-issues/revenue/bonds"},
        {"name": "CBP Form 5106 (importer identity)", "who": "Importer", "note": "Creates/updates your importer of record number.", "link": "https://www.cbp.gov/document/forms/form-5106-createupdate-importer-identity-form"},
    ],
    "EU": [
        {"name": "EORI number", "who": "Importer", "note": "Required to clear goods in the EU.", "link": "https://taxation-customs.ec.europa.eu/customs-4/customs-procedures-import-and-export-0/customs-procedures/economic-operators-registration-and-identification-number-eori_en"},
        {"name": "Customs declaration (H1 / ICS2 ENS)", "who": "Customs broker / carrier", "note": "Import declaration plus ICS2 safety & security pre-arrival data.", "link": "https://taxation-customs.ec.europa.eu/customs-4/customs-security/ics2_en"},
        {"name": "Import VAT & duty under TARIC", "who": "Importer", "note": "Duty from the TARIC measure for your HS code; VAT usually recoverable.", "link": "https://ec.europa.eu/taxation_customs/dds2/taric/taric_consultation.jsp"},
    ],
    "GB": [
        {"name": "UK EORI (GB) number", "who": "Importer", "note": "Required to import into Great Britain.", "link": "https://www.gov.uk/eori"},
        {"name": "Customs declaration (CDS)", "who": "Customs broker", "note": "Import declaration on the Customs Declaration Service.", "link": "https://www.gov.uk/guidance/making-an-import-declaration"},
    ],
    "NG": [
        {"name": "Form M", "who": "Importer via bank", "note": "Mandatory pre-import declaration on the CBN trade portal.", "link": "https://trade.cbn.gov.ng/"},
        {"name": "PAAR (Pre-Arrival Assessment Report)", "who": "Nigeria Customs", "note": "Issued after Form M; needed for clearance.", "link": "https://customs.gov.ng/"},
        {"name": "SONCAP certificate", "who": "SON-accredited agent", "note": "Required for regulated products.", "link": "https://son.gov.ng/"},
    ],
    "AU": [
        {"name": "Full Import Declaration", "who": "Customs broker", "note": "Required for goods over AUD 1,000 via ICS.", "link": "https://www.abf.gov.au/importing-exporting-and-manufacturing/importing"},
        {"name": "BICON import conditions check", "who": "Importer", "note": "Biosecurity conditions; timber packaging must be treated.", "link": "https://bicon.agriculture.gov.au/"},
    ],
    "CA": [
        {"name": "CARM / Business Number import account", "who": "Importer", "note": "Required to account for goods with CBSA.", "link": "https://www.cbsa-asfc.gc.ca/services/carm-gcra/menu-eng.html"},
    ],
    "IN": [
        {"name": "Bill of Entry (ICEGATE)", "who": "Customs broker", "note": "Import declaration filed electronically.", "link": "https://www.icegate.gov.in/"},
        {"name": "Importer-Exporter Code (IEC)", "who": "Importer", "note": "Mandatory for importers in India.", "link": "https://www.dgft.gov.in/"},
    ],
}


def docs_for(dest_cc: str | None, product: str, handling: str, mode: str) -> list[dict]:
    import re
    docs = [dict(d) for d in BASE_DOCS]
    key = "EU" if dest_cc in EU_MEMBERS else dest_cc
    for d in DEST_DOCS.get(key or "", []):
        if mode not in ("ocean_fcl", "ocean_lcl") and "ISF" in d["name"]:
            continue
        docs.append(dict(d))
    if key not in DEST_DOCS:
        docs.append({"name": f"Import declaration for {geo.COUNTRIES.get(dest_cc or '', ('destination',))[0]}", "who": "Customs broker",
                     "note": "Requirements vary by country; confirm with a local broker.", "link": "https://www.wcoomd.org/"})
    p, h = (product or "").lower(), (handling or "").lower()
    docs.append({"name": "ISPM-15 compliant wood packaging", "who": "Exporter", "note": "If you use wooden pallets or crates they must be heat-treated and stamped.", "link": "https://www.ippc.int/en/core-activities/standards-setting/ispms/"})
    if re.search(r"food|organic|agri|produce|fruit|vegetable|grain|meat|fish|seed|coffee|cocoa|nut|rice", p) or "organic" in h:
        docs.append({"name": "Phytosanitary / health certificate", "who": "Origin authority", "note": "Plant or food-safety certification for the destination market.", "link": "https://www.ippc.int/en/"})
        if dest_cc == "US":
            docs.append({"name": "FDA Prior Notice", "who": "Importer / broker", "note": "Required before food shipments arrive in the US.", "link": "https://www.fda.gov/food/importing-food-products-united-states/prior-notice-imported-foods"})
    if re.search(r"battery|batteries|lithium|chemical|paint|aerosol|perfume", p) or "hazard" in h:
        docs.append({"name": "Dangerous Goods Declaration (IMDG / IATA DGR)", "who": "Shipper", "note": "Hazardous cargo declaration; carriers may refuse without it.", "link": "https://www.imo.org/en/OurWork/Safety/Pages/DangerousGoods-default.aspx"})
        docs.append({"name": "Safety Data Sheet + UN38.3 test summary (batteries)", "who": "Manufacturer", "note": "Required for lithium batteries in transport.", "link": "https://unece.org/transport/dangerous-goods"})
    if "refrigerat" in h or "frozen" in h:
        docs.append({"name": "Reefer temperature log / setpoint instructions", "who": "Shipper / carrier", "note": "Proof of cold-chain integrity on arrival.", "link": "https://www.fao.org/"})
    if re.search(r"electronic|device|phone|laptop|charger|battery|appliance", p):
        docs.append({"name": "Product conformity marking (FCC / CE / UKCA)", "who": "Manufacturer", "note": "Safety/EMC conformity required by most markets.", "link": "https://single-market-economy.ec.europa.eu/single-market/ce-marking_en"})
    if re.search(r"textile|cotton|apparel|garment|shirt|tee|fabric|clothing", p):
        docs.append({"name": "Fibre content & origin labelling", "who": "Manufacturer", "note": "Most markets require fibre content and country-of-origin labels.", "link": "https://www.ftc.gov/business-guidance/resources/threading-your-way-through-labeling-requirements-under-textile-wool-acts"})
        if dest_cc == "US":
            docs.append({"name": "UFLPA supply-chain tracing (cotton)", "who": "Importer", "note": "Be ready to prove cotton is not linked to Xinjiang; CBP detains shipments under UFLPA.", "link": "https://www.cbp.gov/trade/forced-labor/UFLPA"})
    return docs


def sourcing_for(origin_cc: str | None, product: str) -> list[dict]:
    from urllib.parse import quote
    q = quote(product or "")
    if origin_cc in ("CN", "HK"):
        return [
            {"name": "Alibaba.com", "note": "Largest B2B marketplace for Chinese manufacturers.", "link": f"https://www.alibaba.com/trade/search?SearchText={q}"},
            {"name": "Made-in-China.com", "note": "Supplier directory with factory audits.", "link": f"https://www.made-in-china.com/products-search/hot-china-products/{q}.html"},
            {"name": "Global Sources", "note": "Verified Asian manufacturers and trade shows.", "link": f"https://www.globalsources.com/searchList/products?query={q}"},
        ]
    if origin_cc == "IN":
        return [
            {"name": "IndiaMART", "note": "India's largest B2B directory.", "link": f"https://dir.indiamart.com/search.mp?ss={q}"},
            {"name": "TradeIndia", "note": "Indian manufacturers and exporters.", "link": "https://www.tradeindia.com/"},
        ]
    if origin_cc in ("VN", "TH", "MY", "ID", "PH", "BD", "PK", "LK", "KH"):
        return [
            {"name": "Global Sources", "note": "Asian manufacturers across categories.", "link": f"https://www.globalsources.com/searchList/products?query={q}"},
            {"name": "Alibaba.com (filter by country)", "note": "Use the supplier-country filter.", "link": f"https://www.alibaba.com/trade/search?SearchText={q}"},
            {"name": "Kompass", "note": "Global company directory.", "link": "https://www.kompass.com/"},
        ]
    if origin_cc in EU_MEMBERS or origin_cc in ("GB", "TR", "CH", "NO"):
        return [
            {"name": "Europages", "note": "European B2B manufacturer directory.", "link": f"https://www.europages.co.uk/en/search?q={q}"},
            {"name": "Kompass", "note": "Strong European coverage.", "link": "https://www.kompass.com/"},
        ]
    if origin_cc in ("US", "CA", "MX"):
        return [
            {"name": "Thomasnet", "note": "North American manufacturers and industrial suppliers.", "link": f"https://www.thomasnet.com/search.html?what={q}"},
            {"name": "Kompass", "note": "Company directory.", "link": "https://www.kompass.com/"},
        ]
    return [
        {"name": "Global Sources", "note": "International B2B sourcing platform.", "link": f"https://www.globalsources.com/searchList/products?query={q}"},
        {"name": "Kompass", "note": "Global company directory.", "link": "https://www.kompass.com/"},
    ]
