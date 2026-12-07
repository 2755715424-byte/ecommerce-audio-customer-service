"""听书前端结算入口，复用课程订单、支付回调与权益发放。"""
import hashlib
import json
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from audio_business.config import ENABLE_DEMO_CHECKOUT
from audio_business.database import business_transaction, fetch_all, fetch_one
from audio_business.dependencies import get_current_user_id
from audio_business.errors import bad_request, conflict, not_found
from audio_business.response import ok
from audio_business.routers import trade
from audio_business.utils import money

router = APIRouter(prefix="/api/v1/audio", tags=["听书结算"])
UserId = Annotated[int, Depends(get_current_user_id)]


class CheckoutItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    itemType: Literal["album", "track", "vip_plan"]
    itemId: int = Field(gt=0)


class CheckoutOrder(CheckoutItem):
    expectedAmount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    currencyCode: str = Field(min_length=3, max_length=3)


class CheckoutPayment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    paymentChannel: Literal["balance", "wechat_pay", "alipay"]
    demoConfirmed: bool = False


def item_request(body):
    return trade.OrderItemCreateRequest(itemType=body.itemType, **{
        {"album": "albumId", "track": "trackId", "vip_plan": "vipPlanId"}[body.itemType]: body.itemId,
    })


def remember_request(cursor, user_id, key, payload, action):
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()
    cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (key,))
    cursor.execute("SELECT * FROM support_actions WHERE action_id=%s", (key,))
    previous = cursor.fetchone()
    if previous:
        if previous["user_id"] != user_id or previous["fingerprint"] != fingerprint:
            raise conflict("IDEMPOTENCY_CONFLICT", "该提交标识已用于其他请求，请刷新后重试")
        return previous["response"]
    response = action()
    cursor.execute("INSERT INTO support_actions(action_id,user_id,fingerprint,response) VALUES(%s,%s,%s,%s)",
                   (key, user_id, fingerprint, Jsonb(response)))
    return response


@router.get("/checkout/options")
def checkout_options(user_id: UserId):
    wallet = fetch_one("SELECT currency_code,available_amount,wallet_status FROM wallet_account WHERE user_id=%s ORDER BY id LIMIT 1", (user_id,))
    return ok({"demoEnabled": ENABLE_DEMO_CHECKOUT, "wallet": wallet,
               "channels": ["balance"] + (["wechat_pay", "alipay"] if ENABLE_DEMO_CHECKOUT else [])})


@router.post("/checkout/quote")
def quote_checkout(body: CheckoutItem, user_id: UserId):
    item = trade._quote_order_items([item_request(body)], user_id)[0]
    return ok({"itemType": body.itemType, "itemId": body.itemId, "itemName": item["item_name"],
               "amount": money(item["unit_price"]), "currencyCode": item["currency_code"]})


@router.post("/checkout/orders")
def create_checkout_order(body: CheckoutOrder, user_id: UserId,
                          idempotency_key: Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=60)]):
    with business_transaction() as cursor:
        # 同一用户的下单/结算串行化，防止多标签页重复下单或扣款。
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"checkout-user:{user_id}",))

        def create():
            quote = quote_checkout(body, user_id)["data"]
            if Decimal(str(quote["amount"])) != body.expectedAmount or quote["currencyCode"] != body.currencyCode:
                raise conflict("PRICE_CHANGED", "价格已变化，请返回购买页重新确认")
            column = {"album": "album_id", "track": "track_id", "vip_plan": "vip_plan_id"}[body.itemType]
            existing = fetch_one(f"""SELECT o.* FROM content_order o JOIN content_order_item i ON i.order_id=o.id
                WHERE o.user_id=%s AND o.order_status IN ('created','paying') AND i.item_type=%s AND i.{column}=%s
                AND i.quantity=1 AND o.payable_amount=%s AND o.currency_code=%s
                AND (SELECT count(*) FROM content_order_item WHERE order_id=o.id)=1 ORDER BY o.id DESC LIMIT 1""",
                (user_id, body.itemType, body.itemId, body.expectedAmount, body.currencyCode))
            if existing:
                return {"order": trade._order_payload(existing), "reused": True}
            data = trade.create_order(trade.OrderCreateRequest(
                orderType={"vip_plan": "vip", "album": "album", "track": "track"}[body.itemType],
                items=[item_request(body)]), user_id)["data"]
            return {**data, "reused": False}

        return ok(remember_request(cursor, user_id, "checkout:" + idempotency_key, body.model_dump(mode="json"), create))


@router.post("/orders/{order_no}/pay")
def pay_checkout_order(order_no: str, body: CheckoutPayment, user_id: UserId):
    if body.paymentChannel != "balance" and (not ENABLE_DEMO_CHECKOUT or not body.demoConfirmed):
        raise bad_request("DEMO_CONFIRMATION_REQUIRED", "请确认使用演示支付；该渠道不会产生真实扣款")
    with business_transaction() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (f"checkout-user:{user_id}",))
        cursor.execute("SELECT * FROM content_order WHERE order_no=%s AND user_id=%s FOR UPDATE", (order_no, user_id))
        order = cursor.fetchone()
        if order is None:
            raise not_found("ORDER_NOT_FOUND", "订单不存在")
        if order["order_status"] == "paid":
            payment = fetch_one("SELECT * FROM payment_record WHERE pay_subject_type='content_order' AND pay_subject_id=%s AND payment_status='success' ORDER BY id DESC LIMIT 1", (order["id"],))
            return ok({"order": trade._order_payload(order), "payment": trade._payment_payload(payment) if payment else None, "alreadyPaid": True})
        if order["order_status"] not in {"created", "paying"}:
            raise conflict("PAY_SUBJECT_NOT_PAYABLE", "当前订单状态不可支付")
        # 防止未支付旧订单在商品已被其他订单购买后再次扣款。
        for item in fetch_all("SELECT * FROM content_order_item WHERE order_id=%s", (order["id"],)):
            if item["item_type"] != "vip_plan" and trade._has_active_entitlement(user_id, item):
                raise conflict("ORDER_ITEM_ALREADY_OWNED", "你已拥有该内容，请勿重复付款")
            if item["item_type"] == "vip_plan":
                trade._quote_order_items([trade.OrderItemCreateRequest(itemType="vip_plan", vipPlanId=item["vip_plan_id"])], user_id)
        # 已创建但未完成的渠道切换时关闭旧流水，不能误用旧渠道。
        cursor.execute("""UPDATE payment_record SET payment_status='closed',updated_at=now()
            WHERE pay_subject_type='content_order' AND pay_subject_id=%s AND payment_status IN ('created','processing') AND payment_channel<>%s""",
            (order["id"], body.paymentChannel))
        payment = trade.create_payment(trade.PaymentCreateRequest(paySubjectType="content_order",
            paySubjectId=order["id"], paymentChannel=body.paymentChannel), user_id)["data"]["payment"]
        settled = trade.settle_payment_notification(trade.PaymentNotificationRequest(
            paymentNo=payment["paymentNo"], paymentStatus="success"))["data"]
        updated = fetch_one("SELECT * FROM content_order WHERE id=%s", (order["id"],))
        return ok({**settled, "order": trade._order_payload(updated), "alreadyPaid": False,
                   "isDemo": body.paymentChannel != "balance"})
