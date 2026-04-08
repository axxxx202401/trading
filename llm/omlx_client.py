"""
调用本机 oMLX（OpenAI 兼容 /v1/chat/completions）。
环境变量：OMLX_BASE_URL、OMLX_MODEL、OMLX_API_KEY（oMLX 若开启 API 密钥则必填，与后台配置一致）。
"""

from __future__ import annotations

import json
import os
from collections.abc import Generator
from datetime import datetime, timezone
from typing import Any

import requests

from llm.prompts import SYSTEM_TRADING_ASSISTANT


def _default_as_of_iso() -> str:
    """UTC ISO8601，便于日志与多机器一致；需要本地时区可传入 as_of_iso 覆盖。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_snapshot_user_message(
    symbol: str,
    engine_signal: str,
    score: float,
    snapshot: dict[str, Any] | None = None,
    as_of_iso: str | None = None,
) -> str:
    """构造 user 消息体；默认附带 as_of（当前 UTC），避免模型「时间幻觉」。"""
    payload = {
        "as_of": as_of_iso if as_of_iso is not None else _default_as_of_iso(),
        "symbol": symbol,
        "engine_signal": engine_signal,
        "score": score,
        "snapshot": snapshot or {},
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _read_timeout_sec() -> float:
    """单次 HTTP 读超时；工具多轮 / 本地大模型冷启动易超过 120s，默认 300。"""
    raw = (os.environ.get("OMLX_TIMEOUT_SEC") or "").strip()
    if raw:
        try:
            return max(30.0, float(raw))
        except ValueError:
            pass
    return 300.0


class OMLXClient:
    def __init__(
        self,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        timeout_sec: float | None = None,
    ) -> None:
        self.base_url = (base_url or os.environ.get("OMLX_BASE_URL") or "http://127.0.0.1:8000/v1").rstrip("/")
        self.model = model or os.environ.get("OMLX_MODEL") or "default"
        # 未设置则不发送 Authorization（免密钥本机）；oMLX 开启鉴权时务必设置 OMLX_API_KEY
        self.api_key = api_key if api_key is not None else os.environ.get("OMLX_API_KEY")
        self.timeout_sec = float(timeout_sec) if timeout_sec is not None else _read_timeout_sec()

    def chat(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1024,
    ) -> str:
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key is not None and str(self.api_key).strip() != "":
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        # (connect, read)：连接失败快报错；读等待给足本地推理
        to = (10.0, self.timeout_sec)
        r = requests.post(url, headers=headers, json=body, timeout=to)
        r.raise_for_status()
        data = r.json()
        return data["choices"][0]["message"]["content"]

    def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | None = "auto",
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> dict[str, Any]:
        """完整 /chat/completions JSON，支持 tools / tool_calls 多轮。"""
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key is not None and str(self.api_key).strip() != "":
            headers["Authorization"] = f"Bearer {self.api_key}"
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            body["tools"] = tools
            body["tool_choice"] = tool_choice if tool_choice is not None else "auto"
        # (connect, read)：连接失败快报错；读等待给足本地推理
        to = (10.0, self.timeout_sec)
        r = requests.post(url, headers=headers, json=body, timeout=to)
        r.raise_for_status()
        return r.json()

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 2048,
    ) -> Generator[str, None, None]:
        """流式输出；若服务端忽略 stream 而返回整段 JSON，则拆成小块模拟流式。"""
        url = f"{self.base_url}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.api_key is not None and str(self.api_key).strip() != "":
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        to = (10.0, self.timeout_sec)
        with requests.post(
            url, headers=headers, json=body, stream=True, timeout=to
        ) as r:
            r.raise_for_status()
            ct = (r.headers.get("Content-Type") or "").lower()
            if "application/json" in ct and "event-stream" not in ct:
                data = r.json()
                text = data["choices"][0]["message"]["content"]
                for i in range(0, len(text), 4):
                    yield text[i : i + 4]
                return

            for line in r.iter_lines(decode_unicode=True):
                if not line:
                    continue
                if not line.startswith("data: "):
                    continue
                data = line[6:].strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                choices = chunk.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                content = delta.get("content") or ""
                if content:
                    yield content


def explain_engine_signal(
    symbol: str,
    engine_signal: str,
    score: float,
    snapshot: dict[str, Any] | None = None,
    as_of_iso: str | None = None,
    client: OMLXClient | None = None,
) -> str:
    """便捷方法：system + user → assistant 文本（多为单行 JSON）。"""
    c = client or OMLXClient()
    user_content = build_snapshot_user_message(
        symbol, engine_signal, score, snapshot, as_of_iso=as_of_iso
    )
    return c.chat(
        [
            {"role": "system", "content": SYSTEM_TRADING_ASSISTANT},
            {"role": "user", "content": user_content},
        ]
    )
