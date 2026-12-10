# CargoMind

**Shipment risk forecasts for importers.** Describe a shipment in plain English. CargoMind's agents research freight rates, port congestion, weather, chokepoints, tariffs and your supplier's calendar, then a simulation engine forecasts your arrival date, landed cost and the odds of hitting your need-by date. It finishes with a dated action plan.

Built for small and mid-sized importers who don't have a supply-chain team.

---

## The problem it solves

Small importers learn about delays, surcharges and duty changes after their goods have shipped, when the only option left is to pay. Shipping is unreliable by default, freight and duty costs swing by double digits within one order's life, and the tools that forecast these risks are priced for enterprises. CargoMind gives a small importer the same foresight before booking: how likely the shipment is to be late, what it will really cost, and what to do about it.

## Using it

Describe a shipment in the box (or enter the details manually), check the form, and run the analysis. The results open on a summary with the verdict and four key numbers, then tabs: **Overview** (arrival timeline, risks at a glance, next steps), **What if** (change the ship date, deadline, Incoterm or locked costs and see the forecast update instantly, at no research cost), **Route** (map, route options, discharge ports), **Costs**, **Risks** (evidence and sources), **Action plan**, **Paperwork** and **Ask**.

## What changed from the original prototype

The 2025 prototype (`index.html`) looked good but **nothing behind it was real**. Its 14 "agents" were timed spinners, every number came from a random-number generator seeded by the shipment text, and the "LIVE DATA" badge wasn't backed by any data source. CargoMind 2.0 keeps the idea and the good parts (the document lists, the action plan, the sourcing links) and rebuilds everything else:

| | Prototype | CargoMind 2.0 |
|---|---|---|
| Agents | 14 fake spinners | 8 Claude agents (6 with live web search) + 2 computation engines |
| Risk scores | random 32–88 | researched per shipment, with cited sources and confidence |
| Freight / duty / delay | random | lane rates (live where possible), real container fill, Incoterm-aware landed cost, duty from tariff research |
| Prediction | single random number | Monte Carlo: P10/P50/P90 arrival date and landed cost, on-time probability |
| Route & map | straight line | sea-lane network with real chokepoints (Suez, Bab-el-Mandeb, Malacca, Panama, Hormuz…) and costed alternatives (e.g. Cape of Good Hope) |
| Ports | 4 hard-coded destinations | 107 seaports, 170+ cities in 75 countries, alternative discharge ports with trucking cost |
| Inputs | 9 fields, weak parser | Claude intake (or rules parser), volume, need-by date, Incoterm, locked costs |
| History | none | saved analyses, shareable `/a/<id>` links, re-run with latest data |
| Follow-ups | none | "Ask about this shipment" chat grounded in the analysis |
| Security | user text injected as HTML | everything escaped, URLs sanitised, rate-limited API |

## The agents

| Stage | Agent | Powered by | What it does |
|---|---|---|---|
| 1 | Product & Classification | Claude | HS code, material make-up, packed density, hazmat class, restrictions |
| 1 | Route Planner | engine | Resolves places → gateway ports, shortest sea lane, chokepoints, alternatives, air/rail/road options |
| 2 | Freight Market | Claude + web search | Current lane rate (WCI/FBX/Xeneta/GRIs), trend to ship date, surcharges, booking lead time |
| 2 | Port & Congestion | Claude + web search | Vessel waits, dwell, labour risk at origin and every candidate discharge port |
| 2 | Weather & Climate | Claude + web search | Typhoon/hurricane/monsoon/winter hazards along the route in the shipment window |
| 2 | Geopolitical & Security | Claude + web search | Status of each chokepoint, carrier diversions, sanctions, trade tensions |
| 2 | Tariff & Compliance | Claude + web search | MFN + additional duties (e.g. Section 301), VAT, fees, preferences, upcoming changes |
| 2 | Supplier & Commodity | Claude + web search | Input-material price trends, factory holidays, origin disruptions, goods price drift |
| 3 | Forecast Engine | engine | Landed-cost model and 5,000-run Monte Carlo simulation of delays and costs (same inputs give the same forecast) |
| 4 | Strategy | Claude | Verdict, route recommendation, executive summary, dated action plan, forwarder questions |

Stage-2 agents run in parallel. Each returns a score, a **probability** of a material disruption, a **delay** range and a **cost** range if it hits, plus findings tied to source URLs. Any URL the model cites that didn't come from its own search results is dropped, so cited sources are pages the agents actually retrieved.

### How the forecast works

For each route option the engine builds today's landed cost: goods, main freight (container count from weight *and* volume), local charges, inland trucking, insurance, duty on the right basis (FOB for US/CA/AU, CIF elsewhere), customs fees (e.g. US MPF/HMF) and brokerage. It respects the Incoterm (who pays what), and VAT is shown separately because it's usually recoverable. It then simulates thousands of voyages: each agent's risk fires with its probability and draws a delay and cost from its range, freight rates and goods prices drift by the agents' forecasts, and duty changes hit with the tariff agent's odds. Anything you've marked as **locked** (goods, freight, duty) is held fixed. The result is a distribution, not a guess: most-likely and bad-case arrival and cost, what drives them, and your chance of arriving on time.

### Two modes

* **Live mode** (set `ANTHROPIC_API_KEY`): agents research the web with Claude, cite sources, and the app shows how many searches it ran and the approximate API cost per analysis.
* **Reference mode** (no key): the same pipeline runs on built-in reference data: lane rate baselines, chokepoint risk priors, port congestion profiles, seasonal calendars, HS keyword table. It's useful for demos and development, and is clearly labelled in the UI. If a live call fails mid-analysis, that one agent falls back to reference data and says so.

## Run it

**Windows:** double-click `run.bat`. **macOS / Linux:** `sh run.sh`.

The launcher sets everything up the first time, creates a `.env` file, and starts the app at http://localhost:8000. Open `.env` in a text editor, paste your key after `ANTHROPIC_API_KEY=`, and start it again. The badge in the top-right corner shows **Live** when the key is working and **Offline** when the app is running on reference data.

By hand, if you prefer:

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # add your ANTHROPIC_API_KEY
uvicorn app.main:app --port 8000
```

The app reads `.env` by itself; real environment variables take priority over it.

Docker:

```bash
docker build -t cargomind .
docker run -p 8000:8000 -e ANTHROPIC_API_KEY=sk-ant-... -v $(pwd)/data:/app/data cargomind
```

Render: push the repo and create a Blueprint from `render.yaml` (it adds a persistent disk for the SQLite database), then set `ANTHROPIC_API_KEY` in the dashboard. Any Docker host (Railway, Fly.io, a VM) works the same way. Run **one** worker process: live progress streams are held in memory.

Tests (no API key needed; the live path is exercised against a realistic fake Claude client):

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Configuration

See `.env.example`. The defaults use `claude-sonnet-5-5` for the agents and `claude-haiku-5-5` for intake and geocoding; switch `CARGOMIND_MODEL` to `claude-opus-5-5` for deeper research at higher cost. `CARGOMIND_MAX_SEARCHES` caps web searches per agent (web search is billed per search on top of tokens).

## API

| Method | Path | |
|---|---|---|
| GET | `/api/health` | mode, models, agent catalogue |
| POST | `/api/intake` | `{text, current}` → parsed fields, what's missing, a reply |
| POST | `/api/analyses` | shipment JSON → `{id}` (starts the pipeline) |
| GET | `/api/analyses/{id}/events` | Server-Sent Events: live agent progress |
| GET | `/api/analyses/{id}` | full result |
| GET | `/api/analyses` | recent analyses |
| POST | `/api/analyses/{id}/ask` | follow-up question about an analysis |
| POST | `/api/analyses/{id}/whatif` | re-run the forecast with changed inputs |
| GET | `/api/analyses/{id}/actions.ics` | action plan as a calendar file |
| GET | `/api/places?q=` | place suggestions |

## Project layout

```
app/
  main.py            FastAPI app, SSE, storage, ask, ICS
  pipeline.py        agent orchestration (staged DAG) + result assembly
  agents/            classification, route, 6 research agents, forecast, strategy
  forecast.py        landed cost + Monte Carlo engine
  costing.py         freight, local charges, Incoterms, fees
  llm.py             Claude client: structured outputs, web search, sources, usage
  intake.py          free-text → shipment (Claude or rules)
  reference/         ports, cities, sea-lane graph, rate/tax/seasonal tables
static/              web app (no build step; Chart.js, Leaflet, Archivo font vendored)
tests/               pytest suite incl. fake Claude client
```

## Honest limitations and next steps

* Reference data is planning-grade: rate baselines, congestion profiles and the HS keyword table are approximations, and they're labelled as such. Live mode replaces them per analysis.
* Duties: in reference mode, additional duties (e.g. on China-origin goods into the US) are flagged but not quantified. Always confirm classification and duty with a licensed broker.
* Map tiles come from Esri (nautical and satellite views) and OpenStreetMap (streets), which need no key but are meant for light use with attribution. For a busy public deployment, switch to a paid tile plan (e.g. an ArcGIS, MapTiler or Stadia key) in `BASEMAPS` in `static/app.js`.
* The sea-lane network is coarse (64 hubs). Distances are realistic, but it isn't a nautical routing engine.
* Good next steps:
  1. A watchlist that re-runs saved shipments daily and emails when risk changes.
  2. Real data feeds (AIS vessel positions, a freight-rate API, an official tariff API), for example through Bright Data, which the original prototype mentioned.
  3. Accounts and multi-shipment portfolios.
  4. Prompt caching for the shared shipment brief.

*CargoMind's forecasts are decision support, not freight quotes or legal advice.*
