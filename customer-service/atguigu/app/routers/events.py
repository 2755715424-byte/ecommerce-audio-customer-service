"""与原 WebSocket 并行的 SSE 传输，从原事件表回放，可用 Last-Event-ID 续接。"""
import asyncio
import json
from typing import Annotated
from fastapi import APIRouter, Header, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from atguigu.app.dependecies import UserRoleDep
from atguigu.app.models.models import RealtimeEvent
from atguigu.infrastructure.db import AsyncSessionFactory as session_factory

router = APIRouter(prefix="/api/v1/chat")


@router.get("/events")
async def stream_events(request: Request, user: UserRoleDep,
                        last_event_id: Annotated[int, Header(alias="Last-Event-ID")] = 0):
    async def stream():
        cursor = max(last_event_id, 0)
        while not await request.is_disconnected():
            async with session_factory() as session:
                events = (await session.scalars(select(RealtimeEvent).where(
                    RealtimeEvent.target == user.user_id, RealtimeEvent.id > cursor
                ).order_by(RealtimeEvent.id).limit(100))).all()
            for event in events:
                if await request.is_disconnected():
                    return
                cursor = event.id
                yield f"id: {cursor}\nevent: message\ndata: {json.dumps(event.data, ensure_ascii=False)}\n\n"
                await asyncio.sleep(0)
            if not events:
                yield ": heartbeat\n\n"
            await asyncio.sleep(0.5)
    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
