import asyncio
import json
import os
import sys
from datetime import date, timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.config import Settings  # noqa: E402
from app.intake import parse_rules, parse  # noqa: E402
from app.llm import Claude  # noqa: E402
from app.models import Shipment  # noqa: E402
from app.pipeline import run_analysis  # noqa: E402
from app.reference import routing  # noqa: E402
from fake_claude import FAKE_URL, REAL_URL, FakeClient  # noqa: E402

TODAY = date(2026, 12, 9)


async def _noop(e):
    pass


def run(coro):
    return asyncio.run(coro)


def chairs(**kw):
    d = dict(product="Plastic chairs", origin="Shanghai, China", destination="Los Angeles, USA", weight_kg=20000,
             goods_value_usd=64000, quantity=10000, mode="ocean_fcl", ship_date="2027-03-15", need_by="2027-04-30")
    d.update(kw)
    return Shipment(**d)


# ---------------------------------------------------------------- routing
def test_suez_lane_has_cape_alternative():
    o, d = routing.resolve_place("Shenzhen, China"), routing.resolve_place("Rotterdam")
    rs = routing.all_routes(o, d, "ocean_fcl")
    assert rs[0].mode == "ocean" and "suez" in rs[0].chokepoints
    cape = [r for r in rs if "cape" in r.chokepoints]
    assert cape and cape[0].distance_km > rs[0].distance_km * 1.2


def test_transpacific_distance_plausible():
    o, d = routing.resolve_place("Shanghai"), routing.resolve_place("Los Angeles")
    r = routing.all_routes(o, d, "ocean_fcl")[0]
    assert 5300 < r.distance_km / 1.852 < 6300
    assert 12 < r.port_to_port_days < 22


def test_road_infeasible_across_ocean():
    o, d = routing.resolve_place("Shanghai"), routing.resolve_place("Los Angeles")
    road = [r for r in routing.all_routes(o, d, "road") if r.mode == "road"]
    assert not road or not road[0].feasible


def test_country_only_resolves_to_gateway():
    p = routing.resolve_place("Nigeria")
    assert p.country == "NG" and p.port == "NGAPP"


# ---------------------------------------------------------------- intake
@pytest.mark.parametrize("text,check", [
    ("Plastic chairs from Shanghai, China to Los Angeles, USA, 20000kg at $3.2/kg, ocean fcl, ship September 2027",
     {"weight_kg": 20000, "price_per_kg": 3.2, "mode": "ocean_fcl", "ship_date": "2027-09-15", "destination": "Los Angeles, USA"}),
    ("Fresh tomatoes from Agadir, Morocco to Rotterdam, 18 tons, reefer, ship 15 March 2027, need by April 1",
     {"product": "Fresh tomatoes", "weight_kg": 18000, "handling": "refrigerated", "need_by": "2027-04-01", "ship_date": "2027-03-15"}),
    ("Ship 2 x 40ft of ceramic tiles from Foshan to Lagos, Nigeria, 52 tonnes, value USD 38k, departing 2027-02-10",
     {"product": "Ceramic tiles", "goods_value_usd": 38000, "container": "40ft", "ship_date": "2027-02-10"}),
])
def test_parse_rules(text, check):
    out = parse_rules(text, TODAY)
    for k, v in check.items():
        assert out.get(k) == v, (k, out)


def test_intake_flags_missing_and_past_dates():
    r = run(parse("chairs from Shanghai to LA, ship 2026-01-01", TODAY, None))
    assert "weight_kg" in r["missing"] and "ship_date" in r["missing"]


# ---------------------------------------------------------------- offline pipeline
@pytest.mark.parametrize("s", [
    chairs(),
    Shipment(product="Lithium-ion battery packs", origin="Shenzhen, China", destination="Rotterdam, Netherlands", weight_kg=8000,
             goods_value_usd=116000, ship_date="2027-01-20", handling="hazardous"),
    Shipment(product="Cotton t-shirts", origin="Dhaka, Bangladesh", destination="New York, USA", weight_kg=5000,
             goods_value_usd=30500, mode="ocean_lcl", ship_date="2027-01-10", incoterm="CIF"),
    Shipment(product="Phone chargers", origin="Shenzhen", destination="London, UK", weight_kg=800, goods_value_usd=24000,
             mode="air", ship_date="2027-01-08"),
    Shipment(product="Office chairs", origin="Ningbo", destination="Hamburg", weight_kg=9000, goods_value_usd=70000,
             mode="rail", ship_date="2027-03-01"),
    Shipment(product="Rice", origin="Kano, Nigeria", destination="Accra, Ghana", weight_kg=20000, goods_value_usd=15000,
             mode="road", ship_date="2027-01-15"),
])
def test_offline_pipeline_invariants(s):
    r = run(run_analysis(s, _noop, llm=None, today=TODAY, simulations=800))
    json.dumps(r)
    f = r["forecast"]
    assert 0 <= f["overall_risk"] <= 100
    assert set(r["risks"]) == {"freight", "port", "weather", "geopolitical", "tariff", "supplier"}
    for ro in f["routes"]:
        sim = ro["sim"]
        assert sim["transit_days"]["p10"] <= sim["transit_days"]["p50"] <= sim["transit_days"]["p90"]
        assert sim["landed_cost"]["p10"] <= sim["landed_cost"]["p50"] <= sim["landed_cost"]["p90"]
        assert sim["landed_cost"]["baseline"] >= s.value_usd
    assert sum(1 for ro in f["routes"] if ro["recommended"]) == 1
    assert r["strategy"]["actions"] and r["strategy"]["executive_summary"]
    assert all(a["status"] in ("done", "skipped") for a in r["agents"])
    assert r["routes"] if "routes" in r else True


def test_locking_freight_and_goods_narrows_cost_range():
    base = run(run_analysis(chairs(), _noop, llm=None, today=TODAY, simulations=2000))
    locked = run(run_analysis(chairs(locked=["freight", "goods", "duty"]), _noop, llm=None, today=TODAY, simulations=2000))
    b, l = base["forecast"]["routes"][0]["sim"]["landed_cost"], locked["forecast"]["routes"][0]["sim"]["landed_cost"]
    assert (l["p90"] - l["p10"]) < (b["p90"] - b["p10"])


def test_ddp_buyer_pays_no_freight():
    r = run(run_analysis(chairs(incoterm="DDP"), _noop, llm=None, today=TODAY, simulations=500))
    comps = r["forecast"]["routes"][0]["costs"]["components"]
    assert all(c["payer"] == "supplier" for c in comps if c["key"] != "seller_delta")


def test_us_ocean_has_isf_deadline():
    r = run(run_analysis(chairs(), _noop, llm=None, today=TODAY, simulations=300))
    assert any("ISF" in a["title"] for a in r["strategy"]["actions"])


# ---------------------------------------------------------------- live path (mocked Claude)
def _llm(**kw):
    s = Settings(anthropic_api_key="test", concurrency=4)
    return Claude(s, client=FakeClient(**kw))


@pytest.mark.parametrize("opts", [{}, {"reject_combo": True}, {"prose_wrapped": True}])
def test_live_pipeline_with_fake_claude(opts):
    llm = _llm(**opts)
    events = []

    async def emit(e):
        events.append(e)
    r = run(run_analysis(chairs(), emit, llm=llm, today=TODAY, simulations=800))
    json.dumps(r)
    assert r["live"] is True
    assert all(v["live"] for v in r["risks"].values()), {k: v["data"].get("fallback_reason") for k, v in r["risks"].items()}
    # sources captured from search results; hallucinated URL never becomes a source
    urls = {s["url"] for s in r["sources"]}
    assert REAL_URL in urls and FAKE_URL not in urls
    f0 = r["risks"]["freight"]["findings"]
    assert f0[0]["source_ids"] and f0[1]["source_ids"] == []
    # live freight rate used in costing
    assert r["forecast"]["rate"]["source"] == "live" and r["forecast"]["rate"]["unit_rate"] == 2950
    # tariff total from agent used in duty line (25% of FOB value)
    duty = next(c for c in r["forecast"]["routes"][0]["costs"]["components"] if c["key"] == "duty")
    assert abs(duty["amount"] - 64000 * 0.25) < 1
    # invalid port code from model is ignored
    assert "XXBAD" not in r["risks"]["port"]["data"]["ports"]
    assert r["strategy"]["live"] and r["strategy"]["executive_summary"] == "Live strategy summary."
    assert any(a["title"] == "Negotiate a price cap" for a in r["strategy"]["actions"])
    assert r["usage"]["web_searches"] > 0 and r["usage"]["cost_usd"] > 0
    if opts.get("reject_combo"):
        assert llm._combo_ok is False
    assert events[0]["type"] == "start" and events[-1]["type"] == "done"


def test_live_agent_failure_falls_back():
    llm = _llm()

    async def boom(**kw):
        raise RuntimeError("network down")
    llm.client.messages.create = boom
    r = run(run_analysis(chairs(), _noop, llm=llm, today=TODAY, simulations=300))
    assert all(not v["live"] for v in r["risks"].values())
    assert r["forecast"]["routes"] and r["strategy"]["actions"]
    assert any("live research failed" in w for w in r["warnings"])


def test_llm_geocodes_unknown_place():
    llm = _llm()
    s = Shipment(product="Tomatoes", origin="Agadir", destination="Rotterdam", weight_kg=18000, goods_value_usd=20000,
                 ship_date="2027-03-01", handling="refrigerated")
    r = run(run_analysis(s, _noop, llm=llm, today=TODAY, simulations=300))
    assert r["origin"]["country"] == "MA" and r["origin"]["port"]


# ---------------------------------------------------------------- API
@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CARGOMIND_DB", str(tmp_path / "t.db"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("CARGOMIND_NO_DOTENV", "1")
    import importlib
    import app.config as cfg
    importlib.reload(cfg)
    import app.main as m
    importlib.reload(m)
    from fastapi.testclient import TestClient
    with TestClient(m.app) as c:
        yield c


def test_api_end_to_end(client):
    h = client.get("/api/health").json()
    assert h["ok"] and len(h["agents"]) == 10
    ship = (date.today() + timedelta(days=60)).isoformat()
    body = dict(product="Plastic chairs", origin="Shanghai, China", destination="Los Angeles, USA", weight_kg=20000,
                goods_value_usd=64000, ship_date=ship)
    aid = client.post("/api/analyses", json=body).json()["id"]
    with client.stream("GET", f"/api/analyses/{aid}/events") as resp:
        types = []
        for line in resp.iter_lines():
            if line.startswith("data: "):
                types.append(json.loads(line[6:])["type"])
                if types[-1] in ("result", "error"):
                    break
    assert types[0] == "start" and types[-1] == "result"
    rec = client.get(f"/api/analyses/{aid}").json()
    assert rec["status"] == "done" and rec["result"]["forecast"]["routes"]
    ics = client.get(f"/api/analyses/{aid}/actions.ics")
    assert ics.status_code == 200 and "BEGIN:VEVENT" in ics.text
    assert client.get("/api/analyses").json()[0]["id"] == aid
    assert client.get("/a/" + aid).status_code == 200
    assert client.get("/api/places?q=shen").json()


def test_api_validation(client):
    past = dict(product="x", origin="Shanghai", destination="LA", weight_kg=10, ship_date="2020-01-01")
    r = client.post("/api/analyses", json=past)
    assert r.status_code == 422 and r.json()["detail"][0]["field"] == "ship_date"
    bad = dict(product="x", origin="Shanghai", destination="LA", weight_kg=-5, ship_date="2030-01-01")
    assert client.post("/api/analyses", json=bad).status_code == 422
    assert client.get("/api/analyses/nope").status_code == 404


def test_forecast_is_reproducible():
    a = run(run_analysis(chairs(), _noop, llm=None, today=TODAY, simulations=500))
    b = run(run_analysis(chairs(), _noop, llm=None, today=TODAY, simulations=500))
    assert a["forecast"]["headline"] == b["forecast"]["headline"]
    import subprocess
    code = ("import asyncio,sys;sys.path.insert(0,'.');from datetime import date;from app.models import Shipment;"
            "from app.pipeline import run_analysis\nasync def n(e): pass\n"
            "s=Shipment(product='Plastic chairs',origin='Shanghai, China',destination='Los Angeles, USA',weight_kg=20000,"
            "goods_value_usd=64000,quantity=10000,mode='ocean_fcl',ship_date='2027-03-15',need_by='2027-04-30')\n"
            "print(asyncio.run(run_analysis(s,n,llm=None,today=date(2026,12,9),simulations=500))['forecast']['headline'])")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True,
                         env={**os.environ, "PYTHONHASHSEED": "123", "CARGOMIND_NO_DOTENV": "1"}).stdout.strip()
    assert out == str(a["forecast"]["headline"])


def test_dotenv_loader(tmp_path, monkeypatch):
    import app.config as cfg
    monkeypatch.delenv("CARGOMIND_NO_DOTENV", raising=False)
    monkeypatch.delenv("CM_TEST_A", raising=False)
    monkeypatch.setenv("CM_TEST_B", "from-env")
    env = tmp_path / ".env"
    env.write_text("# comment\nCM_TEST_A='hello'\nCM_TEST_B=from-file\nCM_TEST_EMPTY=\n")
    monkeypatch.setattr(cfg, "Path", lambda *_: type("P", (), {"resolve": lambda s: s, "parent": type("Q", (), {"parent": tmp_path})()})())
    cfg._load_dotenv()
    assert os.environ["CM_TEST_A"] == "hello" and os.environ["CM_TEST_B"] == "from-env" and "CM_TEST_EMPTY" not in os.environ
    monkeypatch.delenv("CM_TEST_A")


def test_what_if_scenarios():
    from app.pipeline import what_if
    base = run(run_analysis(chairs(), _noop, llm=None, today=TODAY, simulations=1500))
    same = what_if(base, {}, TODAY, 1500)
    assert same["headline"] == base["forecast"]["headline"]           # no change -> identical forecast
    earlier = what_if(base, {"shift_days": -14}, TODAY, 1500)
    assert earlier["headline"]["on_time_probability"] >= same["headline"]["on_time_probability"]
    assert earlier["headline"]["arrival_p50"] < same["headline"]["arrival_p50"]
    tight = what_if(base, {"need_by": "2027-04-05"}, TODAY, 1500)
    assert tight["headline"]["on_time_probability"] < same["headline"]["on_time_probability"]
    locked = what_if(base, {"locked": ["freight", "goods", "duty"]}, TODAY, 1500)
    b, l = same["routes"][0]["landed_cost"], locked["routes"][0]["landed_cost"]
    assert (l["p90"] - l["p10"]) < (b["p90"] - b["p10"])
    none = what_if(base, {"clear_need_by": True}, TODAY, 1500)
    assert none["headline"]["on_time_probability"] is None
    with pytest.raises(ValueError):
        what_if(base, {"shift_days": -60, "need_by": None}, date(2027, 3, 1), 500)


def test_what_if_api(client):
    ship = (date.today() + timedelta(days=60)).isoformat()
    need = (date.today() + timedelta(days=100)).isoformat()
    body = dict(product="Plastic chairs", origin="Shanghai, China", destination="Los Angeles, USA", weight_kg=20000,
                goods_value_usd=64000, ship_date=ship, need_by=need)
    aid = client.post("/api/analyses", json=body).json()["id"]
    with client.stream("GET", f"/api/analyses/{aid}/events") as resp:
        for line in resp.iter_lines():
            if line.startswith("data: ") and json.loads(line[6:])["type"] in ("result", "error"):
                break
    r = client.post(f"/api/analyses/{aid}/whatif", json={"shift_days": -10, "incoterm": "DDP"})
    assert r.status_code == 200 and r.json()["scenario"]["incoterm"] == "DDP" and r.json()["routes"]
    assert client.post(f"/api/analyses/{aid}/whatif", json={"need_by": ship}).status_code == 422
    assert client.post("/api/analyses/nope/whatif", json={}).status_code == 404
