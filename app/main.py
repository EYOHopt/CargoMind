"""CargoMind API + web app."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import intake
from .config import settings
from .llm import Claude, SourceBook, Usage
from .models import Shipment
from .pipeline import agent_catalog, run_analysis, what_if
from .reference import geo
from .store import JobRegistry, Store

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("cargomind")

STATIC = Path(__file__).resolve().parent.parent / "static"
app = FastAPI(title="CargoMind", version="2.4.0")
store = Store(settings.db_path)
store.mark_stale_running()
jobs = JobRegistry()
_tasks: set[asyncio.Task] = set()
_llm: Claude | None = Claude(settings) if settings.llm_enabled else None

RATE_LIMIT = int(os.getenv("CARGOMIND_RATE_LIMIT", "30"))  # analyses per IP per hour
_hits: dict[str, deque] = defaultdict(deque)


def _rate_limited(ip: str) -> bool:
    now = time.time()
    q = _hits[ip]
    while q and now - q[0] > 3600:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        return True
    q.append(now)
    return False


def today() -> date:
    return date.today()


# ------------------------------------------------------------------ API
@app.get("/api/health")
def health():
    return {"ok": True, "live": _llm is not None, "model": settings.model if _llm else None,
            "fast_model": settings.fast_model if _llm else None, "web_search": settings.web_search and _llm is not None,
            "agents": agent_catalog(), "today": today().isoformat(), "version": app.version}


class IntakeReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    current: dict = Field(default_factory=dict)


@app.post("/api/intake")
async def api_intake(req: IntakeReq):
    return await intake.parse(req.text, today(), _llm, req.current)


@app.post("/api/analyses")
async def create_analysis(request: Request):
    try:
        body = await request.json()
        s = Shipment.model_validate(body)
    except ValidationError as e:
        raise HTTPException(422, detail=[{"field": ".".join(map(str, err["loc"])), "msg": err["msg"]} for err in e.errors()])
    except json.JSONDecodeError:
        raise HTTPException(400, "Invalid JSON")
    t = today()
    if s.ship_date < t:
        raise HTTPException(422, detail=[{"field": "ship_date", "msg": "Ship date is in the past."}])
    if s.ship_date > t + timedelta(days=550):
        raise HTTPException(422, detail=[{"field": "ship_date", "msg": "Ship date is more than 18 months out; forecasts would be meaningless."}])
    if s.need_by and s.need_by <= s.ship_date:
        raise HTTPException(422, detail=[{"field": "need_by", "msg": "Need-by date must be after the ship date."}])
    ip = request.client.host if request.client else "?"
    if _rate_limited(ip):
        raise HTTPException(429, "Too many analyses from this address. Try again later.")

    aid = store.create(s.model_dump(mode="json"))
    job = jobs.new(aid)

    async def runner():
        try:
            result = await run_analysis(s, job.push, llm=_llm, today=t)
            result["id"] = aid
            store.finish(aid, result)
            await job.push({"type": "result", "id": aid})
        except Exception as e:  # noqa: BLE001
            log.exception("analysis %s failed", aid)
            store.fail(aid, f"{type(e).__name__}: {e}")
            await job.push({"type": "error", "message": "The analysis failed. Please try again."})

    task = asyncio.create_task(runner())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"id": aid}


@app.get("/api/analyses")
def list_analyses(limit: int = 30):
    return store.list(min(100, max(1, limit)))


@app.get("/api/analyses/{aid}")
def get_analysis(aid: str):
    rec = store.get(aid)
    if not rec:
        raise HTTPException(404, "Analysis not found")
    return rec


@app.delete("/api/analyses/{aid}")
def delete_analysis(aid: str):
    if not store.delete(aid):
        raise HTTPException(404, "Analysis not found")
    return {"ok": True}


@app.get("/api/analyses/{aid}/events")
async def events(aid: str, request: Request):
    job = jobs.get(aid)
    rec = store.get(aid)
    if not job and not rec:
        raise HTTPException(404, "Analysis not found")

    async def gen():
        if not job:
            final = {"type": "result", "id": aid} if rec["status"] == "done" else {"type": "error", "message": rec.get("error") or "Analysis not running."}
            yield f"data: {json.dumps(final)}\n\n"
            return
        i = 0
        while True:
            async with job.cond:
                if i >= len(job.events) and not job.done:
                    try:
                        await asyncio.wait_for(job.cond.wait(), timeout=15)
                    except asyncio.TimeoutError:
                        pass
                batch = job.events[i:]
                i = len(job.events)
                finished = job.done and i >= len(job.events)
            if not batch and not finished:
                yield ": keep-alive\n\n"
            for e in batch:
                yield f"data: {json.dumps(e, default=str)}\n\n"
            if finished and any(e.get("type") in ("result", "error") for e in job.events):
                return
            if await request.is_disconnected():
                return

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


class AskReq(BaseModel):
    question: str = Field(..., min_length=1, max_length=1500)
    history: list[dict] = Field(default_factory=list)


def _compact(result: dict) -> dict:
    r = json.loads(json.dumps(result))
    for ro in (r.get("forecast") or {}).get("routes", []):
        ro["route"].pop("path", None)
        ro["sim"].pop("histogram", None)
    for k in ("chokepoints", "agents", "sourcing", "usage"):
        r.pop(k, None)
    r["sources"] = [{"id": s["id"], "title": s["title"], "url": s["url"]} for s in r.get("sources", [])][:40]
    return r


@app.post("/api/analyses/{aid}/ask")
async def ask(aid: str, req: AskReq):
    rec = store.get(aid)
    if not rec or not rec.get("result"):
        raise HTTPException(404, "Analysis not found or not finished")
    if _llm is None:
        return {"answer": "Follow-up questions need a Claude API key. Set ANTHROPIC_API_KEY on the server and restart.", "sources": [], "live": False}
    system = ("You are CargoMind's analyst. Answer the importer's question about THIS analysis using the JSON below. "
              "Be concise and practical, cite figures from the analysis, and say clearly when something is outside it. "
              "You may search the web for fresh facts; never invent numbers. Write plain text in short paragraphs: "
              "no markdown, no asterisks, no headings. Today is " + today().isoformat() +
              ".\n\n<analysis>\n" + json.dumps(_compact(rec["result"]))[:60000] + "\n</analysis>")
    msgs = [{"role": m["role"], "content": str(m["content"])[:4000]} for m in req.history[-8:] if m.get("role") in ("user", "assistant")]
    msgs.append({"role": "user", "content": req.question})
    book, usage = SourceBook(), Usage()
    tools = [_llm._search_tool(2)] if settings.web_search else None
    try:
        blocks, text = await _llm._run_loop(model=settings.model, system=system, messages=msgs, max_tokens=3000,
                                            tools=tools, output_config=None, usage=usage)
    except Exception as e:  # noqa: BLE001
        log.exception("ask failed")
        raise HTTPException(502, f"The question couldn't be answered right now ({type(e).__name__}). Try again in a moment.")
    _llm._harvest_sources(blocks, book, "ask")
    return {"answer": text.strip(), "sources": book.items[:8], "live": True}


class WhatIfReq(BaseModel):
    shift_days: int = Field(0, ge=-60, le=60)
    need_by: date | None = None
    clear_need_by: bool = False
    incoterm: str | None = Field(None, pattern="^(EXW|FCA|FOB|CFR|CIF|DAP|DDP)$")
    locked: list[str] | None = None


@app.post("/api/analyses/{aid}/whatif")
def api_what_if(aid: str, req: WhatIfReq):
    rec = store.get(aid)
    if not rec or not rec.get("result"):
        raise HTTPException(404, "Analysis not found or not finished")
    if not (rec["result"].get("forecast") or {}).get("routes"):
        raise HTTPException(422, "This analysis has no forecast to explore.")
    changes = req.model_dump()
    if req.need_by:
        changes["need_by"] = req.need_by.isoformat()
    try:
        return what_if(rec["result"], changes, today(), settings.simulations)
    except ValidationError:
        raise HTTPException(422, "That scenario isn't valid.")
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/analyses/{aid}/actions.ics")
def actions_ics(aid: str):
    rec = store.get(aid)
    if not rec or not rec.get("result"):
        raise HTTPException(404, "Analysis not found")
    res = rec["result"]
    s = res["shipment"]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    esc = lambda t: str(t).replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;").replace("\n", "\\n")  # noqa: E731
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CargoMind//Action Plan//EN", "CALSCALE:GREGORIAN"]
    for i, a in enumerate((res.get("strategy") or {}).get("actions", [])):
        d = a["due"].replace("-", "")
        nd = (date.fromisoformat(a["due"]) + timedelta(days=1)).isoformat().replace("-", "")
        lines += ["BEGIN:VEVENT", f"UID:{aid}-{i}@cargomind", f"DTSTAMP:{stamp}", f"DTSTART;VALUE=DATE:{d}", f"DTEND;VALUE=DATE:{nd}",
                  f"SUMMARY:{esc('CargoMind: ' + a['title'])}",
                  f"DESCRIPTION:{esc(a['why'] + ' (' + s['product'] + ': ' + s['origin'] + ' to ' + s['destination'] + ')')}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return Response("\r\n".join(lines) + "\r\n", media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="cargomind-{aid}.ics"'})


@app.get("/api/places")
def places(q: str = ""):
    q = q.strip().lower()
    if len(q) < 2:
        return []
    out = []
    for k, (cc, *_rest) in geo.CITIES.items():
        if k.startswith(q) or (len(q) > 3 and q in k):
            out.append(f"{k.title()}, {geo.COUNTRIES[cc][0]}")
    for c, p in geo.PORTS.items():
        if q in p["name"].lower() or q == c.lower():
            out.append(f"Port of {p['name']}, {geo.COUNTRIES[p['country']][0]}")
    return list(dict.fromkeys(out))[:8]


# ------------------------------------------------------------------ web app
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
@app.get("/a/{aid}")
def index(aid: str | None = None):
    return FileResponse(STATIC / "index.html")


@app.exception_handler(404)
async def not_found(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": getattr(exc, "detail", "Not found")}, status_code=404)
    return FileResponse(STATIC / "index.html")
