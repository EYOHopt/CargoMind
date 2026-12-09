"""Free-text intake: turns 'Plastic chairs from Shanghai to LA, 20t, ship March' into a
partial Shipment and tells the UI what is still missing.

Uses Claude (fast model) when available; otherwise a robust rules-based parser.
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta
from typing import Literal, Optional

from pydantic import BaseModel, Field

from .llm import Claude

REQUIRED = ["product", "origin", "destination", "weight_kg", "ship_date"]
RECOMMENDED = ["goods_value_usd", "mode"]

MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTHS["sept"] = 9
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"


def _num(s: str) -> float:
    s = s.replace(",", "").strip()
    mult = 1.0
    if s[-1:].lower() == "k":
        mult, s = 1e3, s[:-1]
    elif s[-1:].lower() == "m":
        mult, s = 1e6, s[:-1]
    return float(s) * mult


def _parse_date(text: str, today: date) -> Optional[date]:
    t = text.lower()
    m = re.search(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            pass
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\.?,?\s*(20\d{{2}})?\b", t)
    if m:
        return _mk(int(m[3]) if m[3] else None, MONTHS[m[2][:4] if m[2][:4] == "sept" else m[2][:3]], int(m[1]), today)
    m = re.search(rf"\b{_MON}\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s*(20\d{{2}})?\b", t)
    if m:
        return _mk(int(m[3]) if m[3] else None, MONTHS[m[1][:3]], int(m[2]), today)
    m = re.search(rf"\b(early|mid|late|end of)?\s*-?\s*{_MON}\.?\s*(20\d{{2}})?\b", t)
    if m:
        day = {"early": 5, "mid": 15, "late": 25, "end of": 28}.get((m[1] or "").strip(), 15)
        return _mk(int(m[3]) if m[3] else None, MONTHS[m[2][:3]], day, today)
    m = re.search(r"\bin\s+(\d+)\s+(day|week|month)s?\b", t)
    if m:
        n = int(m[1])
        return today + timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m[2]])
    if "next month" in t:
        return today + timedelta(days=30)
    if "next week" in t:
        return today + timedelta(days=7)
    return None


def _mk(year: Optional[int], month: int, day: int, today: date) -> Optional[date]:
    y = year or today.year
    try:
        d = date(y, month, min(day, calendar.monthrange(y, month)[1]))
    except ValueError:
        return None
    if year is None and d < today:
        d = date(y + 1, month, min(day, calendar.monthrange(y + 1, month)[1]))
    return d


def parse_rules(text: str, today: date) -> dict:
    t = " " + re.sub(r"\s+", " ", text.strip()) + " "
    out: dict = {}
    m = re.search(r"^\s*(?:ship(?:ping)?|send(?:ing)?|import(?:ing)?|move|moving)?\s*(.+?)\s+from\s+(.+?)\s+to\s+(.+?)(?=,|;|\.\s|\s+(?:by|via|on|in|at|ship|shipping|ready|need|arriv|weigh|around|approx|about|\d)|\s*$)",
                  t, re.I)
    if m:
        from .reference.geo import country_code
        head = _strip_intro(m[1])
        q = re.match(r"^\s*(\d[\d,]*)\s+(?!x\b)", head, re.I)
        if q and not re.match(r"^\s*\d[\d,]*\s*(?:x\b|kg|t\b|tons?|tonnes?)", head, re.I):
            out["quantity"] = int(_num(q[1]))
        out["product"] = _clean_product(m[1])
        out["origin"] = m[2].strip(" ,.")
        dest = m[3].strip(" ,.")
        tail = re.match(r"\s*,\s*([A-Za-z][A-Za-z .']{1,30}?)\s*(?=,|;|\.|$)", t[m.end():])
        if tail and country_code(tail[1]):
            dest = f"{dest}, {tail[1].strip()}"
        out["destination"] = dest
    m2 = re.search(r"(\d[\d,]*(?:\.\d+)?k?)\s*(kgs?|kilograms?|kilos?|t\b|tons?|tonnes?|mt\b|lbs?|pounds?)", t, re.I)
    if m2:
        w = _num(m2[1])
        unit = m2[2].lower()
        if unit.startswith(("t", "mt")):
            w *= 1000
        elif unit.startswith(("lb", "pound")):
            w *= 0.4536
        out["weight_kg"] = round(w, 1)
    m3 = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(cbm|m3|m³|cubic met(?:er|re)s?)", t, re.I)
    if m3:
        out["volume_cbm"] = _num(m3[1])
    m4 = re.search(r"\$\s?(\d+(?:\.\d+)?)\s*(?:/|per)\s*kg|(\d+(?:\.\d+)?)\s*(?:usd|dollars?)\s*(?:/|per)\s*kg", t, re.I)
    if m4:
        out["price_per_kg"] = float(m4[1] or m4[2])
    m5 = re.search(r"(?:worth|value[d]?(?:\s+at)?|valued at|total(?:ling)?|invoice(?:\s+value)?(?:\s+of)?)\s*(?:of\s*)?(?:usd|us\$|\$)\s?(\d[\d,]*(?:\.\d+)?[km]?)|(?:usd|us\$|\$)\s?(\d[\d,]*(?:\.\d+)?[km]?)\s*(?:worth|total|in goods|of goods|value)", t, re.I)
    if m5:
        out["goods_value_usd"] = _num(m5[1] or m5[2])
    m6 = re.search(r"(\d[\d,]*)\s*(units|pieces|pcs|cartons|boxes|pairs|sets|items)\b", t, re.I)
    if m6:
        out["quantity"] = int(_num(m6[1]))
    tl = t.lower()
    if re.search(r"\blcl\b|less than container|shared container", tl):
        out["mode"] = "ocean_lcl"
    elif re.search(r"\bfcl\b|full container|\bocean\b|\bsea\b|\bcontainers?\b|\bvessel\b|\b(20|40)\s?(ft|')", tl):
        out["mode"] = "ocean_fcl"
    elif re.search(r"\bair\b|airfreight|air freight|\bfly\b", tl):
        out["mode"] = "air"
    elif re.search(r"\brail\b|\btrain\b", tl):
        out["mode"] = "rail"
    elif re.search(r"\btruck|\broad\b|\bftl\b|\bltl\b", tl):
        out["mode"] = "road"
    if re.search(r"high.?cube|40\s?hc|40\s?hq", tl):
        out["container"] = "40hc"
    elif re.search(r"\b40\s?(ft|'|foot)", tl):
        out["container"] = "40ft"
    elif re.search(r"\b20\s?(ft|'|foot)", tl):
        out["container"] = "20ft"
    for k, pat in [("refrigerated", r"refrigerat|reefer|chilled"), ("frozen", r"frozen"), ("fragile", r"fragile"),
                   ("hazardous", r"hazard|dangerous goods|\bdg\b|flammable"), ("organic", r"organic")]:
        if re.search(pat, tl):
            out["handling"] = k
            break
    mi = re.search(r"\b(EXW|FCA|FOB|CFR|CIF|DAP|DDP)\b", t)
    if mi:
        out["incoterm"] = mi[1].upper()
    # need-by vs ship date
    nb = re.search(r"(?:need(?:ed)?\s+(?:it|them|these|this|the goods)?\s*(?:there\s+)?by|arrive\s+by|deliver(?:ed|y)?\s+by|must\s+arrive\s+(?:by|before)|before)\s+(.{3,30}?)(?:[,.;]|$)", t, re.I)
    if nb:
        d = _parse_date(nb[1], today)
        if d:
            out["need_by"] = d.isoformat()
        t = t.replace(nb[0], " ")
    sd = re.search(r"(?:ship(?:ping|s)?|ready|depart(?:ing|s)?|leav(?:es|ing)|sail(?:ing)?|load(?:ing)?)\s*(?:date)?\s*(?:on|in|by|around|from|:)?\s*(.{3,30}?)(?:[,.;]|$)", t, re.I)
    d = _parse_date(sd[1], today) if sd else None
    d = d or _parse_date(t, today)
    if d:
        out["ship_date"] = d.isoformat()
    return out


def _strip_intro(p: str) -> str:
    return re.sub(r"^(?:i\s+(?:want|need)\s+to\s+(?:ship|import|send)|we(?:'re| are)\s+(?:shipping|importing|sending)|ship(?:ping)?|send(?:ing)?|import(?:ing)?)\s+",
                  "", p.strip(), flags=re.I)


def _clean_product(p: str) -> str:
    p = _strip_intro(p)
    p = re.sub(r"^(?:air|ocean|sea|rail|road)\s+(?:freight|shipping|cargo)?\s*", "", p.strip(), flags=re.I)
    p = re.sub(r"^\d+\s*x\s*(?:20|40)\s*(?:ft|'|foot)?\s*(?:hc|hq|high\s*cube)?\s*(?:containers?)?\s*(?:of\s+)?", "", p, flags=re.I)
    p = re.sub(r"^\d[\d,.]*\s*(?:kg|kgs|t|tons?|tonnes?)\s*(?:of\s+)?", "", p, flags=re.I)
    p = re.sub(r"^(?:i\s+(?:want|need)\s+to\s+(?:ship|import|send)|ship(?:ping)?|send(?:ing)?|import(?:ing)?|we(?:'re| are)\s+(?:shipping|importing))\s+", "", p.strip(), flags=re.I)
    p = re.sub(r"^\d[\d,]*\s*(?:units|pieces|pcs|cartons|boxes)?\s*(?:of\s+)?", "", p, flags=re.I)
    return p.strip(" ,.").capitalize()


class IntakeOut(BaseModel):
    product: Optional[str]
    origin: Optional[str] = Field(description="City and country, e.g. 'Shenzhen, China'.")
    destination: Optional[str] = Field(description="City and country.")
    weight_kg: Optional[float]
    volume_cbm: Optional[float]
    quantity: Optional[int]
    goods_value_usd: Optional[float] = Field(description="Total goods value in USD if stated or computable.")
    price_per_kg: Optional[float]
    mode: Optional[Literal["ocean_fcl", "ocean_lcl", "air", "rail", "road"]]
    container: Optional[Literal["auto", "20ft", "40ft", "40hc"]]
    ship_date: Optional[str] = Field(description="ISO date YYYY-MM-DD; month only -> 15th; resolve relative dates from today.")
    need_by: Optional[str] = Field(description="ISO date the goods must arrive by, if stated.")
    handling: Optional[Literal["standard", "refrigerated", "frozen", "fragile", "hazardous", "organic"]]
    incoterm: Optional[Literal["EXW", "FCA", "FOB", "CFR", "CIF", "DAP", "DDP"]]
    reply: str = Field(description="One or two friendly sentences confirming what you understood and asking for what's missing.")


async def parse(text: str, today: date, llm: Optional[Claude], current: dict | None = None) -> dict:
    current = {k: v for k, v in (current or {}).items() if v not in (None, "", [])}
    reply = None
    fields: dict = {}
    if llm:
        try:
            out, _ = await llm.structured(
                IntakeOut, model=llm.s.fast_model, max_tokens=1200,
                system=(f"You extract shipment details for a logistics risk tool. Today is {today.isoformat()}. "
                        "Only fill fields the user actually stated or that are unambiguous; use null otherwise. "
                        "Convert tons to kg and lbs to kg. Normalise places to 'City, Country'."),
                prompt=f"Details already known: {current}\n\nUser message: {text}")
            fields = {k: v for k, v in out.model_dump().items() if v not in (None, "") and k != "reply"}
            reply = out.reply
        except Exception:  # noqa: BLE001
            fields = {}
    if not fields:
        fields = parse_rules(text, today)
    merged = {**current, **fields}
    if merged.get("goods_value_usd") is None and merged.get("price_per_kg") and merged.get("weight_kg"):
        merged["goods_value_usd"] = round(merged["price_per_kg"] * merged["weight_kg"], 2)
    missing = [f for f in REQUIRED if not merged.get(f)]
    recommended = [f for f in RECOMMENDED if not merged.get(f)]
    if merged.get("ship_date"):
        try:
            if date.fromisoformat(merged["ship_date"]) < today:
                missing.append("ship_date")
                reply = (reply or "") + " That ship date is in the past - when will the cargo be ready?"
        except ValueError:
            merged.pop("ship_date", None)
            missing.append("ship_date")
    if not reply:
        labels = {"product": "what you're shipping", "origin": "where it ships from", "destination": "where it's going",
                  "weight_kg": "the total weight", "ship_date": "when it will be ready to ship",
                  "goods_value_usd": "the goods value (for duty and insurance)", "mode": "ocean, air, rail or road"}
        if missing:
            reply = "Got it. I still need " + ", ".join(labels[m] for m in dict.fromkeys(missing)) + "."
        elif recommended:
            reply = "That's enough to run. For a sharper forecast, add " + " and ".join(labels[m] for m in recommended) + "."
        else:
            reply = "That's everything I need. Review the details and run the analysis."
    return {"fields": merged, "missing": list(dict.fromkeys(missing)), "recommended": recommended, "reply": reply.strip()}
