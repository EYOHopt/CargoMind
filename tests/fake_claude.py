"""A fake Anthropic AsyncClient that returns realistic Messages API responses."""
from __future__ import annotations

import json
from types import SimpleNamespace

REAL_URL = "https://www.drewry.co.uk/supply-chain-advisors/world-container-index"
REAL_URL2 = "https://www.portoflosangeles.org/business/operations"
FAKE_URL = "https://made-up.example.com/not-in-results"

RISK = dict(score=62, headline="Rates firming ahead of peak", summary="Live summary.", likelihood_pct=40,
            delay_days_low=1, delay_days_likely=4, delay_days_high=9, cost_impact_pct_low=2,
            cost_impact_pct_likely=6, cost_impact_pct_high=14, confidence="medium",
            findings=[{"text": "WCI Shanghai-LA at $2,950/FEU this week.", "source_urls": [REAL_URL]},
                      {"text": "Invented claim.", "source_urls": [FAKE_URL]}],
            recommendations=["Book early.", "Get a fixed rate."])

CANNED = {
    "ClassificationOut": dict(hs_code="9401.80", hs_description="Other seats", hs_confidence="medium",
                              alternative_hs_codes=["9401.79"], materials=[{"name": "PP resin", "share_pct": 70}, {"name": "Labour", "share_pct": 30}],
                              density_kg_per_cbm=80, hazmat=False, hazmat_class=None, special_handling=[], restrictions=[], notes="ok"),
    "FreightOut": dict(RISK, current_rate_usd=2950, rate_basis="Drewry WCI 3 Dec 2026", rate_trend_pct_low=-2,
                       rate_trend_pct_likely=5, rate_trend_pct_high=15, surcharges=["PSS Jan 1"], booking_lead_time_days=30),
    "PortOut": dict(RISK, ports=[{"code": "USLAX", "congestion_score": 35, "vessel_wait_days": 1, "container_dwell_days": 4, "note": "ok"},
                                 {"code": "XXBAD", "congestion_score": 99, "vessel_wait_days": 9, "container_dwell_days": 9, "note": "invalid"}],
                    labour_risk="ILWU contract stable"),
    "WeatherOut": dict(RISK, hazards=[{"name": "Winter storms", "where": "N Pacific", "when": "Mar", "severity": "medium"}]),
    "GeoOut": dict(RISK, chokepoints=[{"key": "malacca", "status": "normal", "note": "fine"}], carriers_diverting=False, sanctions_or_controls=[]),
    "TariffOut": dict(RISK, hs_code_used="9401.80", mfn_rate_pct=0.0,
                      additional_duties=[{"name": "Section 301 List 3", "rate_pct": 25.0, "applies": True, "note": "China origin"}],
                      total_duty_rate_pct=25.0, import_vat_pct=None, other_fees=[{"name": "MPF", "pct_of_value": 0.3464, "flat_usd": None}],
                      preference="none", upcoming_changes=["Review due Q2"]),
    "SupplierOut": dict(RISK, materials=[{"name": "PP resin", "trend": "rising", "change_pct_90d": 4.0, "note": "naphtha"}],
                        origin_events=["Lunar New Year"], goods_cost_change_pct_low=0, goods_cost_change_pct_likely=2,
                        goods_cost_change_pct_high=6, fx_note="CNY stable"),
    "StrategyOut": dict(executive_summary="Live strategy summary.", verdict="go_with_caution", recommended_route_key="ocean",
                        recommendation_reason="Cheapest with acceptable risk.", key_risks=["a", "b", "c"],
                        actions=[{"title": "Negotiate a price cap", "why": "Resin rising.", "days_before_ship": 40, "owner": "supplier", "priority": "high"}],
                        questions_for_forwarder=["q1?"]),
    "PlaceHint": dict(country_iso2="MA", city="Agadir", lat=30.42, lon=-9.6),
    "IntakeOut": dict(product="Chairs", origin="Shanghai, China", destination="Los Angeles, USA", weight_kg=20000, volume_cbm=None,
                      quantity=None, goods_value_usd=64000, price_per_kg=None, mode="ocean_fcl", container=None,
                      ship_date="2027-03-15", need_by=None, handling=None, incoterm=None, reply="Got it."),
}


class FakeMessages:
    def __init__(self, reject_combo=False, pause_first=True, prose_wrapped=False):
        self.calls = []
        self.reject_combo = reject_combo
        self.pause_first = pause_first
        self.prose_wrapped = prose_wrapped
        self._paused = set()

    async def create(self, **kw):
        self.calls.append(kw)
        tools = kw.get("tools") or []
        oc = kw.get("output_config")
        if self.reject_combo and tools and oc:
            import anthropic
            import httpx
            req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
            raise anthropic.BadRequestError("output_config not supported with tools", response=httpx.Response(400, request=req), body=None)
        title = oc["format"]["schema"].get("title") if oc else None
        usage = SimpleNamespace(input_tokens=1000, output_tokens=300, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0, server_tool_use=SimpleNamespace(web_search_requests=1 if tools else 0))
        blocks = []
        if tools:
            key = json.dumps(kw["messages"][0]["content"])[:200]
            blocks += [
                {"type": "text", "text": "Let me search."},
                {"type": "server_tool_use", "id": "srv1", "name": "web_search", "input": {"query": "rates"}},
                {"type": "web_search_tool_result", "tool_use_id": "srv1", "content": [
                    {"type": "web_search_result", "url": REAL_URL, "title": "World Container Index", "encrypted_content": "x", "page_age": "3 Dec 2026"},
                    {"type": "web_search_result", "url": REAL_URL2, "title": "Port of LA ops", "encrypted_content": "y", "page_age": None}]},
            ]
            if self.pause_first and key not in self._paused and len(kw["messages"]) == 1:
                self._paused.add(key)
                return SimpleNamespace(content=blocks, stop_reason="pause_turn", usage=usage)
        if title:
            payload = json.dumps(CANNED[title])
            if self.prose_wrapped:
                payload = "Here is the JSON:\n```json\n" + payload + "\n```"
            blocks.append({"type": "text", "text": payload})
        else:
            blocks.append({"type": "text", "text": "Research notes: WCI $2,950 " + REAL_URL})
        return SimpleNamespace(content=blocks, stop_reason="end_turn", usage=usage)


class FakeClient:
    def __init__(self, **kw):
        self.messages = FakeMessages(**kw)
