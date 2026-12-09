"""SQLite persistence for analyses + in-memory live event streams."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field


class Store:
    def __init__(self, path: str):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.path = path
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("""CREATE TABLE IF NOT EXISTS analyses (
            id TEXT PRIMARY KEY, created_at REAL, status TEXT, shipment TEXT, result TEXT, error TEXT)""")
        self._db.commit()

    def create(self, shipment: dict) -> str:
        aid = uuid.uuid4().hex[:12]
        with self._lock:
            self._db.execute("INSERT INTO analyses VALUES (?,?,?,?,?,?)", (aid, time.time(), "running", json.dumps(shipment), None, None))
            self._db.commit()
        return aid

    def finish(self, aid: str, result: dict):
        with self._lock:
            self._db.execute("UPDATE analyses SET status='done', result=? WHERE id=?", (json.dumps(result, default=str), aid))
            self._db.commit()

    def fail(self, aid: str, error: str):
        with self._lock:
            self._db.execute("UPDATE analyses SET status='error', error=? WHERE id=?", (error[:2000], aid))
            self._db.commit()

    def get(self, aid: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT id, created_at, status, shipment, result, error FROM analyses WHERE id=?", (aid,)).fetchone()
        if not row:
            return None
        return {"id": row[0], "created_at": row[1], "status": row[2], "shipment": json.loads(row[3]),
                "result": json.loads(row[4]) if row[4] else None, "error": row[5]}

    def list(self, limit: int = 30) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT id, created_at, status, shipment, result FROM analyses ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            res = json.loads(r[4]) if r[4] else {}
            f = res.get("forecast") or {}
            out.append({"id": r[0], "created_at": r[1], "status": r[2], "shipment": json.loads(r[3]),
                        "overall_risk": f.get("overall_risk"), "risk_label": f.get("risk_label"),
                        "verdict": (res.get("strategy") or {}).get("verdict"), "live": res.get("live")})
        return out

    def delete(self, aid: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM analyses WHERE id=?", (aid,))
            self._db.commit()
        return cur.rowcount > 0

    def mark_stale_running(self):
        with self._lock:
            self._db.execute("UPDATE analyses SET status='error', error='Server restarted during analysis' WHERE status='running'")
            self._db.commit()


@dataclass
class Job:
    events: list[dict] = field(default_factory=list)
    done: bool = False
    cond: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def push(self, e: dict):
        async with self.cond:
            self.events.append(e)
            if e.get("type") in ("done", "error"):
                self.done = True
            self.cond.notify_all()


class JobRegistry:
    def __init__(self):
        self.jobs: dict[str, Job] = {}

    def new(self, aid: str) -> Job:
        j = Job()
        self.jobs[aid] = j
        # keep memory bounded
        if len(self.jobs) > 200:
            for k in list(self.jobs)[:50]:
                if self.jobs[k].done:
                    self.jobs.pop(k, None)
        return j

    def get(self, aid: str) -> Job | None:
        return self.jobs.get(aid)
