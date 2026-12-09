"""Thin async wrapper around the Claude API used by every agent.

- Structured JSON outputs (validated with Pydantic)
- Optional server-side web search, with every result URL captured as a source
- pause_turn continuation, retries, a two-step fallback if a model/account
  rejects structured output + tools in one request
- Token / search usage tracking per analysis
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any, Type, TypeVar

from pydantic import BaseModel, ValidationError

from .config import Settings

log = logging.getLogger("cargomind.llm")
T = TypeVar("T", bound=BaseModel)

# $ per million tokens (input, output). Used only for the cost estimate shown to users.
PRICES = {
    "claude-fable-5-2": (8.0, 40.0), "claude-opus-5-5": (4.0, 20.0), "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5": (2.0, 10.0), "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-4-6": (3.0, 15.0), "claude-haiku-4-5-20251001": (1.0, 5.0),
}
SEARCH_PRICE = 10.0 / 1000


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    web_searches: int = 0
    calls: int = 0
    cost_usd: float = 0.0

    def add(self, model: str, resp: Any):
        u = getattr(resp, "usage", None)
        if not u:
            return
        it = getattr(u, "input_tokens", 0) or 0
        it += getattr(u, "cache_read_input_tokens", 0) or 0
        it += getattr(u, "cache_creation_input_tokens", 0) or 0
        ot = getattr(u, "output_tokens", 0) or 0
        stu = getattr(u, "server_tool_use", None)
        ws = (getattr(stu, "web_search_requests", 0) or 0) if stu else 0
        self.input_tokens += it
        self.output_tokens += ot
        self.web_searches += ws
        self.calls += 1
        pin, pout = PRICES.get(model, (3.0, 15.0))
        self.cost_usd += it / 1e6 * pin + ot / 1e6 * pout + ws * SEARCH_PRICE

    def to_dict(self):
        return {"input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
                "web_searches": self.web_searches, "calls": self.calls, "cost_usd": round(self.cost_usd, 4)}


@dataclass
class SourceBook:
    """Collects every web source seen during an analysis and assigns stable ids."""
    items: list[dict] = field(default_factory=list)
    _by_url: dict = field(default_factory=dict)

    def add(self, url: str, title: str | None, page_age: str | None, agent: str | None) -> int:
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            return -1
        if url in self._by_url:
            return self._by_url[url]
        sid = len(self.items) + 1
        self.items.append({"id": sid, "url": url, "title": (title or url)[:200], "page_age": page_age, "agent": agent})
        self._by_url[url] = sid
        return sid

    def id_for(self, url: str) -> int | None:
        return self._by_url.get((url or "").strip())


def _schema_for(model: Type[BaseModel]) -> dict:
    from anthropic import transform_schema
    return transform_schema(model)


def _extract_json(text: str) -> Any:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    # last balanced {...} object in the text
    end = t.rfind("}")
    while end != -1:
        depth = 0
        for i in range(end, -1, -1):
            if t[i] == "}":
                depth += 1
            elif t[i] == "{":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[i:end + 1])
                    except json.JSONDecodeError:
                        break
        end = t.rfind("}", 0, end)
    raise LLMError("Model did not return valid JSON")


def _block_dict(b: Any) -> dict:
    if isinstance(b, dict):
        return b
    return b.model_dump(exclude_none=True)


class Claude:
    def __init__(self, settings: Settings, client: Any = None):
        self.s = settings
        if client is None:
            import anthropic
            client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key, max_retries=3, timeout=180.0)
        self.client = client
        self.sem = asyncio.Semaphore(max(1, settings.concurrency))
        self._combo_ok = True  # structured output + web search in one request

    def _search_tool(self, max_uses: int) -> dict:
        tool = {"type": self.s.web_search_tool, "name": "web_search", "max_uses": max_uses}
        if self.s.web_search_tool != "web_search_20250305":
            tool["allowed_callers"] = ["direct"]
        return tool

    async def _create(self, usage: Usage | None, **kw):
        async with self.sem:
            resp = await self.client.messages.create(**kw)
        if usage is not None:
            usage.add(kw.get("model", ""), resp)
        return resp

    async def _run_loop(self, *, model, system, messages, max_tokens, tools, output_config, usage):
        """Call the API, continuing through pause_turn. Returns list of all content blocks + final text."""
        all_blocks: list[dict] = []
        msgs = list(messages)
        for _ in range(5):
            kw = dict(model=model, max_tokens=max_tokens, system=system, messages=msgs)
            if tools:
                kw["tools"] = tools
            if output_config:
                kw["output_config"] = output_config
            resp = await self._create(usage, **kw)
            blocks = [_block_dict(b) for b in resp.content]
            all_blocks.extend(blocks)
            if resp.stop_reason == "pause_turn":
                msgs = msgs + [{"role": "assistant", "content": blocks}]
                continue
            if resp.stop_reason == "max_tokens":
                log.warning("max_tokens reached for %s", model)
            break
        # final answer = text after the last search result block
        last_tool = max([i for i, b in enumerate(all_blocks) if b.get("type") in ("web_search_tool_result", "server_tool_use")] or [-1])
        final_text = "".join(b.get("text", "") for b in all_blocks[last_tool + 1:] if b.get("type") == "text")
        if not final_text.strip():
            final_text = "".join(b.get("text", "") for b in all_blocks if b.get("type") == "text")
        return all_blocks, final_text

    @staticmethod
    def _harvest_sources(blocks: list[dict], book: SourceBook | None, agent: str | None) -> list[int]:
        ids = []
        if book is None:
            return ids
        for b in blocks:
            if b.get("type") == "web_search_tool_result" and isinstance(b.get("content"), list):
                for r in b["content"]:
                    if r.get("type") == "web_search_result":
                        sid = book.add(r.get("url"), r.get("title"), r.get("page_age"), agent)
                        if sid > 0 and sid not in ids:
                            ids.append(sid)
            if b.get("type") == "text":
                for c in b.get("citations") or []:
                    sid = book.add(c.get("url"), c.get("title"), None, agent)
                    if sid > 0 and sid not in ids:
                        ids.append(sid)
        return ids

    async def structured(self, out_model: Type[T], *, system: str, prompt: str, model: str | None = None,
                         search: bool = False, max_searches: int | None = None, max_tokens: int = 6000,
                         usage: Usage | None = None, sources: SourceBook | None = None,
                         agent: str | None = None) -> tuple[T, list[int]]:
        """Return (validated model, ids of sources seen)."""
        model = model or self.s.model
        schema = _schema_for(out_model)
        output_config = {"format": {"type": "json_schema", "schema": schema}}
        use_search = search and self.s.web_search
        tools = [self._search_tool(max_searches or self.s.max_searches)] if use_search else None
        messages = [{"role": "user", "content": prompt}]

        blocks: list[dict] = []
        text = ""
        if tools and self._combo_ok:
            try:
                blocks, text = await self._run_loop(model=model, system=system, messages=messages,
                                                    max_tokens=max_tokens, tools=tools,
                                                    output_config=output_config, usage=usage)
            except Exception as e:  # noqa: BLE001
                if _is_bad_request(e):
                    log.warning("Structured output + web search rejected (%s); switching to two-step mode", e)
                    self._combo_ok = False
                else:
                    raise
        if tools and not self._combo_ok:
            # Step 1: research with search, free text. Step 2: structure it.
            r_blocks, notes = await self._run_loop(
                model=model, system=system + "\n\nResearch the question with web search and write concise notes "
                "with figures, dates and the URL of each source.", messages=messages, max_tokens=max_tokens,
                tools=tools, output_config=None, usage=usage)
            blocks = r_blocks
            messages2 = [{"role": "user", "content": prompt + "\n\n<research_notes>\n" + notes + "\n</research_notes>\n"
                          "Using only these notes (and general knowledge where the notes are silent), produce the JSON."}]
            _, text = await self._run_loop(model=model, system=system, messages=messages2, max_tokens=max_tokens,
                                           tools=None, output_config=output_config, usage=usage)
        elif not tools:
            blocks, text = await self._run_loop(model=model, system=system, messages=messages,
                                                max_tokens=max_tokens, tools=None,
                                                output_config=output_config, usage=usage)

        source_ids = self._harvest_sources(blocks, sources, agent)
        try:
            data = _extract_json(text)
            return out_model.model_validate(data), source_ids
        except (LLMError, ValidationError) as e:
            log.warning("Repairing malformed JSON from %s: %s", agent, e)
            fix_prompt = ("Convert the following into valid JSON matching the required schema. "
                          "Keep all facts and URLs.\n\n" + text[:20000])
            _, text2 = await self._run_loop(model=self.s.fast_model, system="You output only JSON.",
                                            messages=[{"role": "user", "content": fix_prompt}],
                                            max_tokens=max_tokens, tools=None, output_config=output_config,
                                            usage=usage)
            return out_model.model_validate(_extract_json(text2)), source_ids

    async def text(self, *, system: str, messages: list[dict], model: str | None = None,
                   max_tokens: int = 1500, usage: Usage | None = None) -> str:
        _, t = await self._run_loop(model=model or self.s.model, system=system, messages=messages,
                                    max_tokens=max_tokens, tools=None, output_config=None, usage=usage)
        return t.strip()


def _is_bad_request(e: Exception) -> bool:
    try:
        import anthropic
        return isinstance(e, anthropic.BadRequestError)
    except Exception:  # noqa: BLE001
        return False
