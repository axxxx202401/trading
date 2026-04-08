"""互联网搜索：供交易助手工具 web_search 调用（Tavily 优先，否则 DuckDuckGo）。"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from web.settings import get_settings


def _attach_as_of(raw: str) -> str:
    """每条检索结果附带检索时刻，便于模型对齐「当前时间」。"""
    try:
        o = json.loads(raw)
        if isinstance(o, dict):
            now_utc = datetime.now(timezone.utc)
            cn = now_utc.astimezone(timezone(timedelta(hours=8)))
            o["as_of_utc"] = now_utc.isoformat()
            o["as_of_beijing"] = cn.strftime("%Y-%m-%d %H:%M:%S")
            return json.dumps(o, ensure_ascii=False)
    except (json.JSONDecodeError, TypeError):
        pass
    return raw


def _format_tavily_body(data: dict[str, Any]) -> str:
    results = data.get("results") or []
    lines: list[str] = []
    for i, r in enumerate(results, 1):
        title = r.get("title", "")
        url = r.get("url", "")
        content = (r.get("content") or r.get("snippet") or "").strip()
        lines.append(f"[{i}] {title}\n    链接: {url}\n    摘要: {content[:1200]}")
    return "\n\n".join(lines) if lines else "(无结果)"


def _search_tavily(query: str, max_results: int, api_key: str) -> str:
    with httpx.Client(timeout=45.0) as client:
        r = client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
                "include_answer": False,
            },
        )
        r.raise_for_status()
        data = r.json()
    body = _format_tavily_body(data)
    return json.dumps(
        {
            "ok": True,
            "provider": "tavily",
            "query": query,
            "results_text": body,
        },
        ensure_ascii=False,
    )


def _search_duckduckgo(query: str, max_results: int) -> str:
    try:
        from duckduckgo_search import DDGS
    except ImportError as e:
        return json.dumps(
            {
                "ok": False,
                "error": f"duckduckgo_search 未安装: {e}",
                "hint": "请 pip install duckduckgo-search，或在 web/.env 配置 TAVILY_API_KEY",
            },
            ensure_ascii=False,
        )

    lines: list[str] = []
    try:
        with DDGS() as ddgs:
            hits = list(ddgs.text(query, max_results=max_results))
        for i, h in enumerate(hits, 1):
            title = (h.get("title") or "").strip()
            href = (h.get("href") or "").strip()
            body = (h.get("body") or "").strip()
            lines.append(f"[{i}] {title}\n    链接: {href}\n    摘要: {body[:1200]}")
        text = "\n\n".join(lines) if lines else "(无结果)"
        return json.dumps(
            {"ok": True, "provider": "duckduckgo", "query": query, "results_text": text},
            ensure_ascii=False,
        )
    except Exception as e:
        return json.dumps(
            {
                "ok": False,
                "provider": "duckduckgo",
                "error": str(e),
                "hint": "可配置 TAVILY_API_KEY 使用 Tavily，或稍后重试",
            },
            ensure_ascii=False,
        )


def run_web_search(query: str, max_results: int = 5) -> str:
    """
    执行搜索，返回 JSON 字符串（供 tool role 注入模型）。
    """
    query = (query or "").strip()
    max_results = max(1, min(int(max_results or 5), 10))
    if not query:
        return _attach_as_of(json.dumps({"ok": False, "error": "query 不能为空"}, ensure_ascii=False))

    s = get_settings()
    key = (getattr(s, "tavily_api_key", None) or "").strip()
    if key:
        try:
            return _attach_as_of(_search_tavily(query, max_results, key))
        except Exception as e:
            fb = _search_duckduckgo(query, max_results)
            try:
                obj: dict[str, Any] = json.loads(fb)
                if isinstance(obj, dict) and obj.get("ok"):
                    obj["note"] = f"Tavily 不可用，已改用 DuckDuckGo：{e}"
                    return _attach_as_of(json.dumps(obj, ensure_ascii=False))
            except json.JSONDecodeError:
                pass
            return _attach_as_of(
                json.dumps({"ok": False, "provider": "tavily", "error": str(e)}, ensure_ascii=False)
            )

    return _attach_as_of(_search_duckduckgo(query, max_results))
