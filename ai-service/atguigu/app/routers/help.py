"""面向听友的已启用 FAQ 和平台指南检索，沿用现有用户 JWT。"""
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from sqlalchemy import select

from atguigu.app.dependencies import SessionDep, UserDep
from atguigu.app.models.models import FaqEntry
from atguigu.agent.audio.retrieval import search_sources

router = APIRouter(prefix="/api/v1/help", tags=["听友帮助中心"])


@router.get("/faqs")
async def user_faqs(_: UserDep, session: SessionDep):
    rows = (await session.scalars(select(FaqEntry).where(FaqEntry.enabled.is_(True))
        .order_by(FaqEntry.updated_at.desc()).limit(100))).all()
    return [{"id": row.id, "question": row.question, "answer": row.answer,
             "category": row.category, "source": row.source, "is_demo": row.is_demo} for row in rows]


@router.get("/search")
async def search_help(_: UserDep, session: SessionDep,
                      q: Annotated[str, Query(min_length=2, max_length=200)],
                      kind: Literal["faq", "knowledge"] = "knowledge"):
    return {"kind": kind, "query": q, "hits": await search_sources(session, q, kind)}
