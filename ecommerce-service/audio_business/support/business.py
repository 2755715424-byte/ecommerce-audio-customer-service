"""Business adapter: parameterized reads and existing validated write handlers."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
import re
from typing import Any

from fastapi.encoders import jsonable_encoder

from ..database import fetch_all, fetch_one
from ..content_channels import CONTENT_TYPE_SQL, ALIASES, content_audience
from ..errors import bad_request, not_found
from ..routers import tickets, trade
from ..utils import format_datetime, json_value, local_now

ORDER_STATUSES = {
    "created": "待支付",
    "paying": "支付中",
    "paid": "已支付",
    "refunded": "已退款",
    "closed": "已关闭",
    "cancelled": "已取消",
}

CONTENT_TYPES = {
    "audiobook": ("有声书", ("audiobook",)),
    "radio_drama": ("广播剧", ("radio_drama", "radiodrama", "radio")),
    "children_story": ("儿童故事", ("children_story",)),
    "course": ("知识课程", ("course",)),
    "podcast": ("播客", ("podcast",)),
    "program": ("节目", ("program",)),
}
PAYMENT_STATUSES = {"created": "待支付", "paying": "支付中", "success": "支付成功", "failed": "支付失败", "closed": "已关闭"}
REFUND_STATUSES = {"requested": "已申请，待审核", "approved": "审核通过，待退款", "rejected": "已拒绝", "success": "退款成功", "failed": "退款失败"}


MEASURE_WORDS = set("部本集章个套篇首张份些多们次条款批")

CONTENT_STOP_PHRASES = (
    "最近什么时候更新", "什么时候更新", "最近更新时间", "更新时间", "适合什么人群", "适合人群",
    "评分比较高的", "评分比较高的", "评分最高的", "评分高的", "评分较高的", "比较高的", "比较好听的",
    "作者是谁", "主播是谁", "讲师是谁", "主持人是谁", "配音演员", "多少章节", "多少集", "多少章",
    "总时长", "多长时间", "好听的", "最新的", "知识课程",
    "查一下", "介绍一下", "帮我找", "帮我", "我想", "我要", "给我", "有没有", "有哪些", "有什么",
    "一些", "几本", "几个", "找找", "找",
    "儿童故事", "睡前故事", "童话故事", "有声小说", "有声书", "广播剧", "课程", "播客", "节目",
    "小说", "推荐", "查询", "介绍", "了解", "看看", "类的", "类",
    "作者", "主播", "讲师", "主持人", "配音", "演员", "评分", "简介", "时长", "请",
)


def content_keyword(text: str) -> str:
    """将无书名号的内容问题转换为检索词；显式 bookName 不经过此处理。"""
    query = text
    # 长词优先，避免“评分高的”先被“评分”切碎后留下“高的”。
    for term in sorted(CONTENT_STOP_PHRASES, key=len, reverse=True):
        query = query.replace(term, " ")
    query = re.sub(r"[，。！？?！、：:《》]", " ", query).strip()
    query = re.sub(r"^(?:的|是|谁|什么|有|几|吗)+|(?:的|是|谁|什么|有|吗)+$", "", query).strip()
    # “帮我推荐几部广播剧”这类问题清理后会只剩量词“部”，当成书名检索会把结果全过滤掉。
    # 量词和残句不构成检索词，直接视为“没有额外关键词”，由内容类型决定查询范围。
    tokens = [t for t in re.split(r"\s+", query) if t and t not in MEASURE_WORDS]
    query = " ".join(tokens).strip()
    return query[:255] if len(query) >= 2 else ""


def period_filter(column: str, period: str | None) -> tuple[str, list[Any]]:
    if period in (None, "recent"):
        return "", []
    if period not in {"today", "yesterday", "last7days"}:
        raise bad_request("INVALID_TIME_RANGE", "时间范围仅支持今天、昨天、最近七天或最近")
    today = local_now().replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days={"today": 0, "yesterday": 1, "last7days": 6}[period])
    end = today if period == "yesterday" else today + timedelta(days=1)
    return f" AND {column} >= %s AND {column} < %s", [start, end]


def owned_order(order_no: str, user_id: int) -> dict[str, Any]:
    row = fetch_one(
        "SELECT id FROM content_order WHERE order_no=%s AND user_id=%s",
        (order_no, user_id),
    )
    if row is None:
        raise not_found("ORDER_NOT_FOUND", "未找到属于你的订单，请核对订单号")
    return row


class BusinessGateway:
    def read(
        self, action: str, slots: dict[str, Any], text: str, user_id: int
    ) -> dict[str, Any]:
        handlers = {
            "order": self.order,
            "content": self.content,
            "playback": self.playback,
            "membership": self.membership,
            "payment": self.payment,
            "refund_query": self.refund_query,
        }
        handler = handlers.get(action)
        if handler is None:
            raise bad_request("UNSUPPORTED_ACTION", "流程尚未绑定业务接口")
        return jsonable_encoder(handler(slots, text, user_id))

    def order(self, slots: dict[str, Any], text: str, user_id: int) -> dict[str, Any]:
        row = owned_order(slots["orderNo"], user_id)
        data = trade.get_order(int(row["id"]), user_id)["data"]
        order = data["order"]
        items = "、".join(item["itemName"] for item in data["items"]) or "未记录商品"
        status = ORDER_STATUSES.get(order["orderStatus"], order["orderStatus"])
        payments = data["payments"]
        payment_text = (
            "；".join(
                f"{p['paymentStatus']}（{p['paymentAmount']} {p['currencyCode']}，支付时间：{p['paidAt'] or '未支付'}）"
                for p in payments
            )
            or "暂无支付记录"
        )
        return {
            "reply": f"订单 {order['orderNo']}：{status}。购买内容：{items}。"
            f"应付金额 {order['payableAmount']} {order['currencyCode']}。支付情况：{payment_text}",
            "data": data,
        }

    def content(self, slots: dict[str, Any], text: str, user_id: int) -> dict[str, Any]:
        conditions = ["a.album_status='published'"]
        params: list[Any] = []
        kind = slots.get("contentType")
        if not kind:
            kind = next((key for key, (label, _) in CONTENT_TYPES.items() if label in re.sub(r"《[^》]+》", "", text)), None)
        if not kind and any(word in text for word in ('睡前故事', '童话故事')):
            kind = 'children_story'
        if kind:
            if kind not in CONTENT_TYPES:
                raise bad_request("INVALID_CONTENT_TYPE", "不支持的内容类型")
            conditions.append(f"({CONTENT_TYPE_SQL}) = %s")
            params.append(kind)
        if slots.get("albumId"):
            conditions.append("a.id=%s")
            params.append(slots["albumId"])
        elif slots.get("bookName"):
            conditions.append("a.album_title LIKE %s")
            params.append("%" + slots["bookName"] + "%")
        else:
            keyword = slots.get("keyword") or content_keyword(text)
            if keyword:
                # 多个检索词先分别匹配再取交集，避免整句当成一个 LIKE 模式。
                word_clauses = []
                for word in re.split(r"\s+", keyword.strip()):
                    if not word:
                        continue
                    word_clauses.append("""(a.album_title ILIKE %s OR a.summary ILIKE %s OR c.category_name ILIKE %s
                    OR EXISTS (SELECT 1 FROM album_author_rel ar JOIN content_author au ON au.id=ar.author_id
                               WHERE ar.album_id=a.id AND au.yn=1 AND au.author_name ILIKE %s)
                    OR EXISTS (SELECT 1 FROM album_narrator_rel nr JOIN content_narrator n ON n.id=nr.narrator_id
                               WHERE nr.album_id=a.id AND n.yn=1 AND n.narrator_name ILIKE %s))""")
                    params.extend([f"%{word}%"] * 5)
                if word_clauses:
                    conditions.append("(" + " AND ".join(word_clauses) + ")")
        rows = fetch_all(
            f"""SELECT a.id,a.album_title,a.album_type,a.summary,a.rating_score,a.track_count,
                       a.total_duration_seconds,a.publish_status,a.updated_at,a.age_rating,c.category_name,
                       {CONTENT_TYPE_SQL} AS content_type,
                       (SELECT MAX(t.published_at) FROM audio_track t WHERE t.album_id=a.id AND t.track_status='published') AS latest_track_published_at,
                       (SELECT STRING_AGG(au.author_name, '、' ORDER BY ar.sort_no)
                        FROM album_author_rel ar JOIN content_author au ON au.id=ar.author_id
                        WHERE ar.album_id=a.id AND au.yn=1) AS authors,
                       (SELECT JSON_AGG(JSON_BUILD_OBJECT('name',n.narrator_name,'role',nr.narrator_role) ORDER BY nr.sort_no)
                        FROM album_narrator_rel nr JOIN content_narrator n ON n.id=nr.narrator_id
                        WHERE nr.album_id=a.id AND n.yn=1) AS narrators
                FROM audio_album a JOIN dim_audio_category c ON c.id=a.category_id
                WHERE {" AND ".join(conditions)}
                ORDER BY a.rating_score DESC,a.play_count DESC,a.id DESC LIMIT 5""",
            tuple(params),
        )
        if not rows:
            return {
                "reply": f"没有查到符合条件的已上架{CONTENT_TYPES[kind][0] if kind else '内容'}。请核对名称和内容分类；尚未标注此类型的节目不会混入查询结果。",
                "data": {"albums": [], "contentType": kind},
            }
        lines = []
        for row in rows:
            row_kind = row.get('content_type') or ALIASES.get(row['album_type'], row['album_type'])
            people = row['narrators'] or []
            names = lambda roles: '、'.join(p['name'] for p in people if p['role'] in roles) or '资料未提供'
            row['contentType'] = row_kind
            row['audience'] = content_audience(row.get('summary'))
            intro = row['summary'] or '资料未提供'
            base = f"《{row['album_title']}》（{CONTENT_TYPES[row_kind][0]}）："
            if row_kind in ('audiobook', 'children_story'):
                detail = f"作者 {row['authors'] or '资料未提供'}，主播 {names({'main','narrator'})}，评分 {row['rating_score']}，已更新 {row['track_count']} 章"
            elif row_kind == 'radio_drama':
                detail = f"配音演员 {names({'actor','voice_actor','cast'})}，已更新 {row['track_count']} 集"
            elif row_kind == 'course':
                detail = f"讲师 {names({'teacher','instructor','lecturer'})}，时长 {row['total_duration_seconds']} 秒，适合人群：{row['audience'] or '资料未提供'}"
            else:
                detail = f"主持人 {names({'host'})}，已更新 {row['track_count']} 集"
            updated = format_datetime(row['latest_track_published_at']) or '资料未提供'
            lines.append(base + detail + f"。最近章节发布时间：{updated}；更新频率：资料未提供。简介：{intro[:400]}")
        return {
            "reply": "\n".join(lines) + "\n可在内容详情中查看章节和购买权限。",
            "data": {"albums": rows, "contentType": kind},
        }

    def payment(self, slots: dict[str, Any], text: str, user_id: int) -> dict[str, Any]:
        return self.transactions("payment", slots, user_id)

    def refund_query(self, slots: dict[str, Any], text: str, user_id: int) -> dict[str, Any]:
        return self.transactions("refund", slots, user_id)

    def transactions(self, kind: str, slots: dict[str, Any], user_id: int) -> dict[str, Any]:
        # 内容订单（包含会员购买）及充值订单均通过订单归属约束，不能只凭流水号查询。
        conditions = ["COALESCE(o.user_id,ro.user_id)=%s"]
        params: list[Any] = [user_id]
        joins = """FROM payment_record p
            LEFT JOIN content_order o ON p.pay_subject_type='content_order' AND o.id=p.pay_subject_id
            LEFT JOIN recharge_order ro ON p.pay_subject_type='recharge_order' AND ro.id=p.pay_subject_id"""
        if slots.get('orderNo'):
            conditions.append("COALESCE(o.order_no,ro.recharge_no)=%s")
            params.append(slots['orderNo'])
        if slots.get('paymentNo'):
            conditions.append("p.payment_no=%s")
            params.append(slots['paymentNo'])
        if kind == 'refund':
            joins += " JOIN refund_record r ON r.payment_id=p.id"
            if slots.get('refundNo'):
                conditions.append("r.refund_no=%s")
                params.append(slots['refundNo'])
        column = "r.requested_at" if kind == 'refund' else "p.created_at"
        period_sql, period_params = period_filter(column, slots.get('timeRange'))
        fields = "r.*,p.payment_no,p.currency_code" if kind == 'refund' else "p.*"
        rows = fetch_all(
            f"SELECT {fields},COALESCE(o.order_no,ro.recharge_no) AS order_no {joins} "
            f"WHERE {' AND '.join(conditions)}{period_sql} ORDER BY {column} DESC,{'r' if kind == 'refund' else 'p'}.id DESC LIMIT 10",
            tuple(params + period_params),
        )
        lines = []
        for row in rows:
            if kind == 'payment':
                lines.append(f"支付流水 {row['payment_no']}，订单 {row['order_no']}：{PAYMENT_STATUSES.get(row['payment_status'], row['payment_status'])}，"
                             f"金额 {row['payment_amount']} {row['currency_code']}，渠道 {row['payment_channel']}，支付时间 {format_datetime(row['paid_at']) or '未记录'}。")
            else:
                lines.append(f"退款单 {row['refund_no']}，订单 {row['order_no']}：{REFUND_STATUSES.get(row['refund_status'], row['refund_status'])}，"
                             f"申请金额 {row['refund_amount']} {row['currency_code']}，申请时间 {format_datetime(row['requested_at'])}，"
                             f"处理时间 {format_datetime(row['handled_at']) or '未记录'}，退款成功时间 {format_datetime(row['refunded_at']) or '未记录'}。")
        reply = "\n".join(lines) or f"未查到属于你的{'支付' if kind == 'payment' else '退款'}记录，请核对单号或时间范围。"
        if rows:
            reply += "\n以上为当前查询结果，最多展示最近 10 条。"
        if kind == 'refund' and rows:
            reply += "退款状态以业务记录为准，银行实际到账时间需以支付渠道为准。"
        return {"reply": reply, "data": {"records": rows, "limit": 10, "filters": slots}}

    def playback(
        self, slots: dict[str, Any], text: str, user_id: int
    ) -> dict[str, Any]:
        conditions = ["p.user_id=%s"]
        params: list[Any] = [user_id]
        if slots.get("albumId"):
            conditions.append("p.album_id=%s")
            params.append(slots["albumId"])
        elif slots.get("bookName"):
            conditions.append("a.album_title LIKE %s")
            params.append(f"%{slots['bookName']}%")
        # Historical queries use play_session, not today's overwritten listening_progress.
        period = slots.get("timeRange", "recent")
        today = local_now().replace(hour=0, minute=0, second=0, microsecond=0)
        if period in {"today", "yesterday", "last7days"}:
            start = today - timedelta(
                days={"today": 0, "yesterday": 1, "last7days": 6}[period]
            )
            end = today if period == "yesterday" else today + timedelta(days=1)
            conditions.append("p.play_start_at >= %s AND p.play_start_at < %s")
            params.extend([start, end])
        rows = fetch_all(
            f"""SELECT a.album_title,t.track_title,t.track_no,p.end_position_seconds,
                       t.duration_seconds,p.play_start_at,p.play_end_at
                FROM play_session p JOIN audio_album a ON a.id=p.album_id
                JOIN audio_track t ON t.id=p.track_id WHERE {" AND ".join(conditions)}
                ORDER BY p.play_start_at DESC,p.id DESC LIMIT 10""",
            tuple(params),
        )
        lines = [
            f"《{r['album_title']}》第 {r['track_no']} 章《{r['track_title']}》，"
            f"进度 {r['end_position_seconds']}/{r['duration_seconds']} 秒，"
            f"播放时间 {format_datetime(r['play_start_at'])}。"
            for r in rows
        ]
        return {
            "reply": "\n".join(lines) or "该范围内没有查到你的播放记录。",
            "data": {"records": rows},
        }

    def membership(
        self, slots: dict[str, Any], text: str, user_id: int
    ) -> dict[str, Any]:
        member = fetch_one(
            "SELECT member_level,member_status,valid_from,valid_to FROM member_account WHERE user_id=%s",
            (user_id,),
        )
        plans = fetch_all(
            "SELECT plan_name,member_level,duration_days,sale_price_amount,currency_code,benefit_payload FROM vip_plan WHERE yn=1 ORDER BY sale_price_amount,id"
        )
        for plan in plans:
            plan["benefit_payload"] = json_value(plan["benefit_payload"], {})
        reply = (
            (
                f"当前会员等级 {member['member_level']}，记录状态 {member['member_status']}，"
                f"有效期 {format_datetime(member['valid_from']) or '未记录'} 至 "
                f"{format_datetime(member['valid_to']) or '未记录'}。"
            )
            if member
            else "未查到会员账户。"
        )
        reply += "\n当前套餐：" + (
            "；".join(
                f"{p['plan_name']}，{p['duration_days']} 天，{p['sale_price_amount']} {p['currency_code']}"
                for p in plans
            )
            or "暂无在售套餐"
        )
        return {"reply": reply, "data": {"membership": member, "plans": plans}}

    def prepare_refund(self, slots: dict[str, Any], user_id: int) -> dict[str, Any]:
        order = owned_order(slots["orderNo"], user_id)
        payment = fetch_one(
            "SELECT id FROM payment_record WHERE pay_subject_type='content_order' AND pay_subject_id=%s AND payment_status='success' ORDER BY id DESC LIMIT 1",
            (order["id"],),
        )
        if payment is None:
            raise bad_request(
                "PAYMENT_NOT_REFUNDABLE", "订单没有成功支付记录，无法申请退款"
            )
        rows = fetch_all(
            """SELECT i.id,i.quantity,i.payable_amount,
                      COALESCE(r.quantity,0) AS refunded_quantity,COALESCE(r.amount,0) AS refunded_amount
               FROM content_order_item i LEFT JOIN (
                   SELECT ri.order_item_id,SUM(ri.refund_quantity) AS quantity,SUM(ri.refund_amount) AS amount
                   FROM refund_record_item ri JOIN refund_record r ON r.id=ri.refund_id
                   WHERE r.payment_id=%s AND r.refund_status IN ('requested','approved','success')
                   GROUP BY ri.order_item_id
               ) r ON r.order_item_id=i.id WHERE i.order_id=%s ORDER BY i.id""",
            (payment["id"], order["id"]),
        )
        items = []
        for row in rows:
            amount = Decimal(str(row["payable_amount"])) - Decimal(
                str(row["refunded_amount"])
            )
            quantity = int(row["quantity"]) - int(row["refunded_quantity"])
            if slots["refundType"] == "partial":
                if row["id"] != slots["orderItemId"]:
                    continue
                requested = Decimal(slots["refundAmount"])
                if requested <= 0 or requested > amount or quantity < 1:
                    raise bad_request(
                        "INVALID_REFUND_AMOUNT", "退款金额或可退数量不合法"
                    )
                amount, quantity = requested, 1
            if amount > 0 and quantity > 0:
                items.append(
                    {
                        "orderItemId": row["id"],
                        "refundQuantity": quantity,
                        "refundAmount": str(amount),
                    }
                )
        if not items:
            raise bad_request(
                "NO_REFUNDABLE_ITEMS", "没有可退明细，请核对订单明细或查询已有退款"
            )
        return {
            "paymentId": payment["id"],
            "refundReason": slots["refundReason"],
            "items": items,
        }

    def prepare_ticket(self, slots: dict[str, Any], user_id: int) -> dict[str, Any]:
        if slots["orderNo"] != "无订单":
            owned_order(slots["orderNo"], user_id)
        return {}

    def write(
        self, action: str, slots: dict[str, Any], preview: dict[str, Any], user_id: int
    ) -> dict[str, Any]:
        if action == "refund":
            data = trade.create_refund(
                trade.RefundCreateRequest.model_validate(preview), user_id
            )["data"]
            reply = f"退款申请已提交，退款单号 {data['refund']['refundNo']}，状态 {data['refund']['refundStatus']}。申请提交不代表退款到账。"
        elif action == "ticket":
            order = (
                owned_order(slots["orderNo"], user_id)
                if slots["orderNo"] != "无订单"
                else None
            )
            type_map = {
                "playback": "usage_feedback",
                "complaint": "other",
                "refund": "payment_issue",
                "account": "account_issue",
            }
            body = tickets.SupportTicketCreateRequest(
                ticketType=type_map[slots["ticketType"]],
                relatedType="content_order" if order else "none",
                relatedId=order["id"] if order else None,
                ticketTitle=f"{slots['ticketType']}：{slots['issueDescription'][:100]}",
                ticketContent=slots["issueDescription"],
            )
            data = tickets.create_support_ticket(body, user_id)["data"]
            reply = f"工单已提交，工单号 {data['ticketNo']}，状态 {data['ticketStatus']}。处理时限尚未配置，请在工单详情关注处理进度。"
        else:
            raise bad_request("UNSUPPORTED_ACTION", "不支持的提交操作")
        return jsonable_encoder({"reply": reply, "data": data})
