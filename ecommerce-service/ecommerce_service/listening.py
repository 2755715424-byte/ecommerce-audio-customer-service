"""把课程听书业务 API 接入原业务服务，共用原 JWT、角色和服务间鉴权。"""

from contextlib import asynccontextmanager
import hashlib
import hmac
import importlib
import json
import os
import re
import time
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, Query
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
import psycopg
from psycopg_pool import PoolTimeout
from psycopg.types.json import Jsonb

from audio_business import dependencies
from audio_business.database import db_cursor, fetch_all, fetch_one, business_transaction
from audio_business.errors import AppError
from audio_business.support.business import BusinessGateway, ORDER_STATUSES, owned_order
from audio_business.utils import format_datetime
from ecommerce_service.common.auth import Principal, create_access_token, current_principal, require_roles
from ecommerce_service.common.config import get_settings
from ecommerce_service.schemas import DemoLoginRequest


def _demo_ids(env_name: str, default: str) -> set[str]:
    """演示后台账号白名单；默认只保留课程自带的两个账号。"""
    raw = os.getenv(env_name, default)
    return {item.strip() for item in raw.split(",") if item.strip()}


def audio_user_id(principal: Annotated[Principal, Depends(current_principal)]) -> int:
    match = re.fullmatch(r"audio_user_([0-9]{1,9})", principal.user_id)
    if principal.role != "user" or not match:
        raise HTTPException(403, "请使用听书用户账号")
    user_id = int(match[1])
    if not fetch_one("SELECT id FROM user_account WHERE id=%s AND account_status='normal'", (user_id,)):
        raise HTTPException(404, "用户不存在或不可用")
    return user_id


def optional_audio_user_id(authorization: Annotated[str | None, Header()] = None) -> int | None:
    if not authorization:
        return None
    from ecommerce_service.common.auth import decode_access_token
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Bearer token required")
    return audio_user_id(decode_access_token(authorization.split(" ", 1)[1]))


class ToolRequest(BaseModel):
    action: Literal["content", "order", "playback", "membership", "payment", "refund_query", "refund", "ticket"]
    mode: Literal["read", "preview", "commit"] = "read"
    slots: dict[str, Any] = Field(default_factory=dict)
    text: str = Field(default="", max_length=4000)
    action_id: str | None = Field(default=None, min_length=1, max_length=80)
    preview: dict[str, Any] = Field(default_factory=dict)


class TicketUpdate(BaseModel):
    status: Literal["processing", "resolved", "closed"]
    result: str = Field(min_length=2, max_length=2000)


def result(data):
    return {"success": True, "code": "OK", "data": data}


def order_dto(row: dict, items: list[dict]) -> dict:
    return {
        "id": row["order_no"], "business_id": row["id"], "status": row["order_status"],
        "status_label": ORDER_STATUSES.get(row["order_status"], row["order_status"]),
        "total_amount": float(row["payable_amount"]), "created_at": format_datetime(row["created_at"]),
        "items": [{"product_id": str(i["id"]), "product_name": i["item_name"],
                   "quantity": i["quantity"], "unit_price": float(i["unit_price_amount"])} for i in items],
    }


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # 只增加幂等回执表，不初始化或重置课程业务数据。
        with db_cursor() as (_, cursor):
            cursor.execute("""CREATE TABLE IF NOT EXISTS support_actions (
                action_id varchar(80) PRIMARY KEY, user_id bigint NOT NULL REFERENCES user_account(id),
                fingerprint text NOT NULL, response jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now())""")
            cursor.execute("""CREATE TABLE IF NOT EXISTS support_ticket_events (
                id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                ticket_id bigint NOT NULL REFERENCES support_ticket(id), staff_id varchar(40) NOT NULL,
                previous_status varchar(32) NOT NULL, status varchar(32) NOT NULL,
                result text NOT NULL, created_at timestamptz NOT NULL DEFAULT now())""")
        yield

    app = FastAPI(title="电商小二 · 听书业务服务", version="1.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:5174", "http://127.0.0.1:5174"
    ], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
    app.dependency_overrides[dependencies.get_current_user_id] = audio_user_id
    app.dependency_overrides[dependencies.get_optional_current_user_id] = optional_audio_user_id
    for name in ("content", "search", "playback", "library", "interactions", "trade", "wallet", "users", "tickets", "creator"):
        app.include_router(importlib.import_module(f"audio_business.routers.{name}").router)
    from ecommerce_service.checkout import router as checkout_router
    app.include_router(checkout_router)

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"success": False, "code": exc.code, "message": exc.message})

    @app.exception_handler(PoolTimeout)
    async def pool_timeout(_: Request, exc: PoolTimeout):
        import logging
        logging.getLogger(__name__).error("听书连接池等待超时", exc_info=exc)
        return JSONResponse(status_code=503, content={"success": False, "code": "STORAGE_UNAVAILABLE", "message": "听书数据服务繁忙，请稍后重试"})

    @app.exception_handler(psycopg.Error)
    async def storage_error(_: Request, exc: psycopg.Error):
        import logging
        logging.getLogger(__name__).error("Listening database error", exc_info=exc)
        return JSONResponse(status_code=503, content={"success": False, "code": "STORAGE_UNAVAILABLE", "message": "听书数据服务暂时不可用"})

    @app.get("/health")
    def health():
        row = fetch_one("SELECT EXTRACT(EPOCH FROM now()) AS db_epoch")
        skew = round(float(row["db_epoch"]) - time.time(), 1) if row else None
        return {
            "status": "ok",
            "service": "ecommerce-service",
            "domain": "audio",
            # 数据库服务器与本机时钟差；绝对值超过 60 秒时跨午夜的时间范围查询会偏。
            "db_clock_skew_seconds": skew,
            "db_clock_ok": skew is not None and abs(skew) <= 60,
        }

    @app.get("/api/v1/demo/users")
    def demo_users():
        rows = fetch_all("SELECT id,nickname FROM user_account WHERE account_status='normal' ORDER BY id LIMIT 10")
        return [{"id": f"audio_user_{r['id']:03d}", "name": r["nickname"] or f"听友 {r['id']}"} for r in rows]

    @app.post("/api/v1/auth/demo-token")
    def login(body: DemoLoginRequest):
        principal = Principal(user_id=body.user_id, role=body.role)
        if body.role == "user":
            audio_user_id(principal)
            row = fetch_one("SELECT nickname FROM user_account WHERE id=%s", (int(body.user_id.rsplit('_', 1)[1]),))
            name = row["nickname"]
        elif body.role == "staff" and body.user_id in _demo_ids("DEMO_STAFF_IDS", "agent_001"):
            name = "人工客服"
        elif body.role == "admin" and body.user_id in _demo_ids("DEMO_ADMIN_IDS", "admin_001"):
            name = "运营管理员"
        else:
            raise HTTPException(403, "演示账号与角色不匹配")
        return {"access_token": create_access_token(principal), "principal": principal.model_dump(), "display_name": name}

    @app.get("/api/v1/audio/catalog")
    def catalog():
        rows = fetch_all("""SELECT a.*,c.category_name FROM audio_album a JOIN dim_audio_category c ON c.id=a.category_id
                            WHERE album_status='published' ORDER BY rating_score DESC,play_count DESC LIMIT 24""")
        return result([{"id": str(r["id"]), "name": r["album_title"], "category": r["category_name"],
                        "album_type": r["album_type"], "rating": float(r["rating_score"]), "track_count": r["track_count"],
                        "description": r["summary"]} for r in rows])

    @app.get("/api/v1/audio/orders")
    def orders(user_id: Annotated[int, Depends(audio_user_id)]):
        rows = fetch_all("SELECT * FROM content_order WHERE user_id=%s ORDER BY created_at DESC LIMIT 100", (user_id,))
        if not rows:
            return result([])
        # 一次取回本页所有明细，避免每条订单再开一个连接（原 N+1 查询）。
        items = fetch_all(
            "SELECT * FROM content_order_item WHERE order_id = ANY(%s) ORDER BY id",
            ([row["id"] for row in rows],),
        )
        grouped: dict[int, list[dict]] = {}
        for item in items:
            grouped.setdefault(item["order_id"], []).append(item)
        return result([order_dto(row, grouped.get(row["id"], [])) for row in rows])

    @app.get("/api/v1/audio/orders/{order_no}")
    def order(order_no: str, user_id: Annotated[int, Depends(audio_user_id)]):
        record = owned_order(order_no, user_id)
        row = fetch_one("SELECT * FROM content_order WHERE id=%s", (record["id"],))
        dto = order_dto(row, fetch_all("SELECT * FROM content_order_item WHERE order_id=%s ORDER BY id", (row["id"],)))
        dto["details"] = BusinessGateway().order({"orderNo": order_no}, "", user_id)["data"]
        return result(dto)

    @app.get("/api/v1/audio/membership")
    def membership(user_id: Annotated[int, Depends(audio_user_id)]):
        return result(BusinessGateway().read("membership", {}, "", user_id))

    @app.get("/api/v1/audio/playback")
    def playback(user_id: Annotated[int, Depends(audio_user_id)],
                 period: Annotated[Literal['today', 'yesterday', 'last7days', 'recent'], Query(alias='timeRange')] = 'recent',
                 keyword: Annotated[str, Query(max_length=100)] = ''):
        return result(BusinessGateway().read("playback", {"timeRange": period, "bookName": keyword.strip()}, "", user_id))

    @app.get('/api/v1/audio/payments')
    def payments(user_id: Annotated[int, Depends(audio_user_id)],
                 order_no: Annotated[str | None, Query(alias='orderNo', max_length=64)] = None,
                 payment_no: Annotated[str | None, Query(alias='paymentNo', max_length=64)] = None,
                 period: Annotated[Literal['today', 'yesterday', 'last7days', 'recent'], Query(alias='timeRange')] = 'recent'):
        filters = {k: v for k, v in {'orderNo': order_no, 'paymentNo': payment_no, 'timeRange': period}.items() if v}
        return result(BusinessGateway().read('payment', filters, '', user_id))

    @app.get('/api/v1/audio/refunds')
    def refunds(user_id: Annotated[int, Depends(audio_user_id)],
                order_no: Annotated[str | None, Query(alias='orderNo', max_length=64)] = None,
                payment_no: Annotated[str | None, Query(alias='paymentNo', max_length=64)] = None,
                refund_no: Annotated[str | None, Query(alias='refundNo', max_length=64)] = None,
                period: Annotated[Literal['today', 'yesterday', 'last7days', 'recent'], Query(alias='timeRange')] = 'recent'):
        filters = {k: v for k, v in {'orderNo': order_no, 'paymentNo': payment_no, 'refundNo': refund_no, 'timeRange': period}.items() if v}
        return result(BusinessGateway().read('refund_query', filters, '', user_id))

    @app.get("/api/v1/admin/summary")
    def summary(_: Annotated[Principal, Depends(require_roles("admin"))]):
        return {"users": fetch_one("SELECT count(*) AS n FROM user_account")["n"],
                "orders": fetch_one("SELECT count(*) AS n FROM content_order")["n"],
                "after_sales": fetch_one("SELECT count(*) AS n FROM refund_record")["n"],
                "tickets": fetch_one("SELECT count(*) AS n FROM support_ticket")["n"]}

    @app.get("/api/v1/admin/tickets")
    def list_staff_tickets(_: Annotated[Principal, Depends(require_roles("staff", "admin"))]):
        return fetch_all("SELECT id,ticket_no,user_id,ticket_type,related_type,related_id,ticket_title,ticket_content,ticket_status,handle_result,submitted_at,handled_at,closed_at FROM support_ticket ORDER BY submitted_at DESC,id DESC LIMIT 100")

    @app.patch("/api/v1/admin/tickets/{ticket_id}")
    def handle_ticket(ticket_id: int, body: TicketUpdate,
                      staff: Annotated[Principal, Depends(require_roles("staff", "admin"))]):
        if len(body.result.strip()) < 2:
            raise HTTPException(422, "请填写处理说明")
        with db_cursor() as (_, cursor):
            cursor.execute("SELECT * FROM support_ticket WHERE id=%s FOR UPDATE", (ticket_id,))
            previous=cursor.fetchone()
            if not previous:
                raise HTTPException(404, "工单不存在")
            transitions={"submitted":{"processing","resolved","closed"},"processing":{"processing","resolved","closed"},"resolved":{"closed"},"closed":set()}
            if body.status not in transitions.get(previous["ticket_status"],set()):
                raise HTTPException(409, "当前工单状态不能进行此操作")
            cursor.execute("""UPDATE support_ticket SET ticket_status=%s,handle_result=%s,handled_at=now(),
                closed_at=CASE WHEN %s='closed' THEN now() ELSE closed_at END,updated_at=now() WHERE id=%s""",
                (body.status,staff.user_id+"："+body.result.strip(),body.status,ticket_id))
            cursor.execute("INSERT INTO support_ticket_events(ticket_id,staff_id,previous_status,status,result) VALUES(%s,%s,%s,%s,%s)",
                (ticket_id,staff.user_id,previous["ticket_status"],body.status,body.result.strip()))
        return {"id":ticket_id,"status":body.status}

    @app.get("/api/v1/admin/tickets/{ticket_id}/events")
    def ticket_events(ticket_id: int, _: Annotated[Principal, Depends(require_roles("staff", "admin"))]):
        return fetch_all("SELECT staff_id,previous_status,status,result,created_at FROM support_ticket_events WHERE ticket_id=%s ORDER BY id",(ticket_id,))

    @app.post("/internal/v1/audio/tools")
    def tools(body: ToolRequest, user_id: Annotated[int, Depends(audio_user_id)],
              internal_token: Annotated[str | None, Header(alias="X-Internal-Service-Token")] = None):
        if not internal_token or not hmac.compare_digest(internal_token, get_settings().internal_service_token):
            raise HTTPException(403, "Internal service token required")
        gateway = BusinessGateway()
        if body.mode == "read":
            if body.action not in {"content", "order", "playback", "membership", "payment", "refund_query"}:
                raise HTTPException(422, "该操作需要确认流程")
            return result(gateway.read(body.action, body.slots, body.text, user_id))
        if body.action not in {"refund", "ticket"}:
            raise HTTPException(422, "不支持的写入操作")
        if body.mode == "preview":
            preview = (gateway.prepare_refund(body.slots, user_id) if body.action == "refund"
                       else gateway.prepare_ticket(body.slots, user_id))
            return result({"preview": preview})
        if not body.action_id:
            raise HTTPException(422, "提交缺少幂等标识")
        fingerprint = hashlib.sha256(json.dumps({"action": body.action, "slots": body.slots, "preview": body.preview},
                                               sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        # 业务写入和回执处于同一 PostgreSQL 事务，重试不重复退款/建单。
        with business_transaction() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (body.action_id,))
            cursor.execute("SELECT * FROM support_actions WHERE action_id=%s", (body.action_id,))
            previous = cursor.fetchone()
            if previous:
                if previous["user_id"] != user_id or previous["fingerprint"] != fingerprint:
                    raise HTTPException(409, "幂等标识已用于其他请求")
                return result(previous["response"])
            # 复用用户已确认的金额快照；底层退款接口会加锁复核剩余额度。
            response = gateway.write(body.action, body.slots, body.preview, user_id)
            cursor.execute("INSERT INTO support_actions(action_id,user_id,fingerprint,response) VALUES(%s,%s,%s,%s)",
                           (body.action_id, user_id, fingerprint, Jsonb(response)))
            return result(response)

    return app
