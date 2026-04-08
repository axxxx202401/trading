from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from web.database import SessionLocal
from web.deps import get_db_session, require_token
from web.models import LlmConversation, LlmMessage
from web.services.conversation_title import conversation_title_from_user_text, display_title
from web.services.llm_context import build_messages_for_chat
from web.services.llm_tools import run_chat_with_tools
from web.settings import get_settings

_root = Path(__file__).resolve().parent.parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))


router = APIRouter(prefix="/llm", tags=["llm"])


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    include_context: bool = False
    conversation_id: int | None = None
    context_hours: int = Field(
        default=24,
        ge=1,
        le=168,
        description="仅传统模式：附带流水时 UTC 回溯小时数。工具模式下由 get_journal_recent 参数决定。",
    )
    include_account: bool = False
    use_tools: bool = Field(
        default=True,
        description=(
            "默认 true：function calling 调用账户/流水/盈亏/币安 income 与订单等工具（见 llm_tools.TRADING_TOOLS），不预附带全文。"
            "为 false 时使用 include_context / include_account 全文附带（兼容旧客户端）。"
        ),
    )


def _first_user_content(messages: list[ChatMessage]) -> str | None:
    for m in messages:
        if m.role == "user" and (m.content or "").strip():
            return m.content
    return None


def _persist_latest_user_message_only(body: ChatRequest, conv_id: int, db: Session) -> None:
    """
    前端每次请求携带完整多轮 transcript，若逐条插入所有 user 会导致同一句在库里重复多份。
    仅持久化本轮「最后一条」用户消息。
    """
    user_msgs = [m for m in body.messages if m.role == "user" and (m.content or "").strip()]
    if not user_msgs:
        return
    last = user_msgs[-1]
    db.add(LlmMessage(conversation_id=conv_id, role="user", content=last.content))


@router.post("/chat")
def chat(
    body: ChatRequest,
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    from llm.omlx_client import OMLXClient
    from llm.settings import load_llm_section

    s = get_settings()
    cfg_path = s.trading_root / "binance" / "config.yaml"
    load_llm_section(str(cfg_path))

    msgs = build_messages_for_chat(
        db,
        [m.model_dump() for m in body.messages],
        body.include_context,
        context_hours=body.context_hours,
        trading_root=s.trading_root,
        include_account=body.include_account,
        use_tools=body.use_tools,
    )
    client = OMLXClient()
    if body.use_tools:
        text = run_chat_with_tools(
            client,
            msgs,
            s.trading_root,
            db,
            temperature=0.2,
            max_tokens=8192,
        )
    else:
        text = client.chat(msgs, temperature=0.2, max_tokens=2048)

    conv_id = body.conversation_id
    first_user = _first_user_content(body.messages)
    new_title = conversation_title_from_user_text(first_user)
    if conv_id is None:
        conv = LlmConversation(title=new_title, model=client.model)
        db.add(conv)
        db.flush()
        conv_id = conv.id
    else:
        conv = db.get(LlmConversation, conv_id)
        if conv is None:
            conv = LlmConversation(title=new_title, model=client.model)
            db.add(conv)
            db.flush()
            conv_id = conv.id

    _persist_latest_user_message_only(body, conv_id, db)
    db.add(LlmMessage(conversation_id=conv_id, role="assistant", content=text))
    db.commit()

    return {"reply": text, "conversation_id": conv_id}


def _sse(obj: dict[str, Any]) -> str:
    return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"


@router.post("/chat/stream")
def chat_stream(
    body: ChatRequest,
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    """SSE：逐段推送模型输出，末尾附带 done + conversation_id。"""
    from llm.omlx_client import OMLXClient
    from llm.settings import load_llm_section

    s = get_settings()
    cfg_path = s.trading_root / "binance" / "config.yaml"
    load_llm_section(str(cfg_path))

    msgs = build_messages_for_chat(
        db,
        [m.model_dump() for m in body.messages],
        body.include_context,
        context_hours=body.context_hours,
        trading_root=s.trading_root,
        include_account=body.include_account,
        use_tools=body.use_tools,
    )
    client = OMLXClient()

    conv_id = body.conversation_id
    first_user = _first_user_content(body.messages)
    new_title = conversation_title_from_user_text(first_user)
    if conv_id is None:
        conv = LlmConversation(title=new_title, model=client.model)
        db.add(conv)
        db.flush()
        conv_id = conv.id
    else:
        conv = db.get(LlmConversation, conv_id)
        if conv is None:
            conv = LlmConversation(title=new_title, model=client.model)
            db.add(conv)
            db.flush()
            conv_id = conv.id

    _persist_latest_user_message_only(body, conv_id, db)
    db.commit()

    def gen():
        try:
            if body.use_tools:
                full = run_chat_with_tools(
                    client,
                    msgs,
                    s.trading_root,
                    db,
                    temperature=0.2,
                    max_tokens=8192,
                )
                step = 8
                for i in range(0, len(full), step):
                    yield _sse({"text": full[i : i + step]})
            else:
                parts: list[str] = []
                for chunk in client.chat_stream(msgs, temperature=0.2, max_tokens=2048):
                    parts.append(chunk)
                    yield _sse({"text": chunk})
                full = "".join(parts)
            if full:
                sess = SessionLocal()
                try:
                    sess.add(
                        LlmMessage(
                            conversation_id=conv_id,
                            role="assistant",
                            content=full,
                        )
                    )
                    sess.commit()
                finally:
                    sess.close()
            yield _sse({"done": True, "conversation_id": conv_id})
        except Exception as e:
            yield _sse({"error": str(e)})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations")
def list_conversations(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    limit: int = Query(50, ge=1, le=100),
):
    from sqlalchemy import select

    q = select(LlmConversation).order_by(LlmConversation.created_at.desc()).limit(limit)
    rows = list(db.execute(q).scalars().all())
    ids = [r.id for r in rows]
    first_user_by_conv: dict[int, str] = {}
    if ids:
        mq = (
            select(LlmMessage)
            .where(LlmMessage.conversation_id.in_(ids), LlmMessage.role == "user")
            .order_by(LlmMessage.conversation_id, LlmMessage.created_at.asc(), LlmMessage.id.asc())
        )
        for m in db.execute(mq).scalars().all():
            if m.conversation_id not in first_user_by_conv:
                first_user_by_conv[m.conversation_id] = m.content or ""
    items = []
    for r in rows:
        t = display_title(r.title, first_user_by_conv.get(r.id))
        items.append({"id": r.id, "title": t, "created_at": r.created_at.isoformat()})
    return {"items": items}


@router.get("/conversations/{conversation_id}/messages")
def get_conversation_messages(
    conversation_id: int,
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    from sqlalchemy import select

    conv = db.get(LlmConversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    q = (
        select(LlmMessage)
        .where(LlmMessage.conversation_id == conversation_id)
        .order_by(LlmMessage.created_at.asc(), LlmMessage.id.asc())
    )
    rows = db.execute(q).scalars().all()
    first_user: str | None = None
    for r in rows:
        if r.role == "user" and (r.content or "").strip():
            first_user = r.content
            break
    shown_title = display_title(conv.title, first_user)
    return {
        "conversation_id": conversation_id,
        "title": shown_title,
        "items": [
            {"role": r.role, "content": r.content, "created_at": r.created_at.isoformat()}
            for r in rows
        ],
    }


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: int,
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    """删除会话及其消息（外键 CASCADE）。"""
    conv = db.get(LlmConversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    db.delete(conv)
    db.commit()
    return {"ok": True, "id": conversation_id}
