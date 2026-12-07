"""原 Agent 的听书任务扩展：配置流程、槽位、任务栈与提交确认。"""
from __future__ import annotations
import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4
from pydantic import ValidationError
from .models import BookObject, OrderObject, MessageRequest, SlotInput

CONFIG_DIR = Path(__file__).resolve().parent
CONFIRM = {"确认", "确认提交", "提交", "是的", "确定"}
CANCEL = {"取消", "取消任务", "取消退款", "取消工单", "不办了", "不用了"}
RESUME = {"继续", "恢复", "继续之前的任务", "恢复任务"}

class AppError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message
        super().__init__(message)

def bad_request(code, message):
    return AppError(code,message)

class AudioFlowManager:
    def __init__(self, gateway=None):
        self.gateway = gateway
        self.flows = json.loads((CONFIG_DIR / "flows.json").read_text(encoding="utf-8"))
        self.validate_config()

    def validate_config(self) -> None:
        actions = {
            "order",
            "content",
            "playback",
            "membership",
            "payment",
            "refund_query",
            "faq",
            "knowledge",
            "refund",
            "ticket",
        }
        for name, flow in self.flows.items():
            if flow.get("action") not in actions or not isinstance(
                flow.get("label"), str
            ):
                raise ValueError(f"流程 {name} 缺少有效的 label/action")
            if not isinstance(flow.get("required"), list) or not isinstance(
                flow.get("keywords"), list
            ):
                raise TypeError(f"流程 {name} 的 required/keywords 必须为列表")
            slots = flow["required"] + flow.get("oneOf", [])
            if any(
                slot not in SlotInput.model_fields
                or slot not in flow.get("prompts", {})
                for slot in slots
            ):
                raise ValueError(f"流程 {name} 使用了无效槽位或缺少对应追问")
            if bool(flow.get("write")) != (flow["action"] in {"refund", "ticket"}):
                raise ValueError(f"流程 {name} 的写入动作必须启用提交确认")

    def missing(self, task: dict[str, Any]) -> str | None:
        flow = self.flows[task["name"]]
        slots = task["slots"]
        required = list(flow["required"])
        if flow["action"] == "refund" and slots.get("refundType") == "partial":
            required += ["orderItemId", "refundAmount"]
        for name in required:
            if not slots.get(name):
                return name
        if flow.get("oneOf") and not any(slots.get(name) for name in flow["oneOf"]):
            return flow["oneOf"][0]
        return None

    def prompt(self, task: dict[str, Any]) -> str:
        missing = self.missing(task)
        if missing:
            return self.flows[task["name"]]["prompts"][missing]
        return "请回复“确认提交”办理，或“取消”终止；修改信息后需要重新确认。"

    def detect(self, request: MessageRequest, task: dict[str, Any] | None) -> list[str]:
        if request.intent:
            if request.intent not in self.flows:
                raise bad_request("INVALID_INTENT", "不支持的任务类型")
            return [request.intent]
        text = re.sub(r"《[^》]+》", "", request.text)
        if task and self.missing(task) in {"refundReason", "issueDescription"}:
            explicit_task = re.search(
                r"^(?:请|帮我|麻烦)?(?:我要|我想|查询|查一下|查|提交|申请|看看)", text
            )
            question = any(
                word in text
                for word in ("规则", "指南", "版权", "下载", "权益", "进度", "状态", "记录", "支付情况", "？", "?")
            )
            if not explicit_task and not question:
                return []
        # Short answers to a slot are data, rather than a request to switch tasks.
        if (
            task
            and self.missing(task) == "ticketType"
            and text in {"播放异常", "投诉", "退款", "账号问题"}
        ):
            return []
        if task and (text in {"全额退款", "部分退款"} or text.startswith("退款原因")):
            return []
        if any(word in text for word in ("平台规则", "使用指南", "常见问题", "操作指南")):
            return ["knowledge"]
        if any(word in text.lower() for word in (
            "权益", "福利", "会员有什么", "会员能", "会员可以", "退款规则", "退款政策",
            "退款条件", "能退款吗", "可以退款吗", "下载", "缓存", "离线", "版权", "授权", "转载",
        )) or re.search(r"(?:能否|可不可以|能不能|是否可以|可否)退(?:款|钱|费)", text) or (any(word in text for word in ('退钱', '退费')) and any(word in text for word in ('规则', '政策', '条件'))) or ("退款" in text and any(word in text for word in ("一般", "通常", "时限", "多久到账"))
               and not any(word in text for word in ("我的", "这笔", "这单", "订单号", "ORD"))):
            return ["faq"]
        refund_lookup = "退款" in text and any(word in text for word in (
            "进度", "状态", "记录", "结果", "到账", "退了没", "退到哪", "查询", "查一下", "查查", "单号",
        ))
        if refund_lookup and not re.search(r"(?:我要|我想|申请|办理|提交)退款.*(?:并|再|同时|另外|顺便|然后|还)", text):
            return ["refund_query"]
        if re.search(r"(?i)(?<![A-Z0-9_-])(?:RF|REF)[A-Z0-9_-]{2,61}(?![A-Z0-9_-])", text):
            return ["refund_query"]
        if re.search(r"(?i)(?<![A-Z0-9_-])PAY[A-Z0-9_-]{2,61}(?![A-Z0-9_-])", text):
            return ["payment"]
        if any(word in text for word in ("规则", "指南", "怎么用")):
            return ["knowledge"]
        if ("工单" in text or "投诉" in text) and not re.search(
            r"(?:我要|申请)退款.*(?:工单|投诉)", text
        ):
            return ["ticket"]
        candidates = [
            name
            for name, flow in self.flows.items()
            if any(word.lower() in text.lower() for word in flow["keywords"])
        ]
        if (
            re.search(r"查.*订单|订单.*(状态|支付)|支付.*订单", text)
            and "order" not in candidates
        ):
            candidates.append("order")
        # A book mentioned in a playback question is its subject, not a second task.
        if "playback" in candidates:
            candidates = [name for name in candidates if name != "content"]
        if "payment" in candidates and "order" in candidates and not re.search(r"并|同时|另外", text):
            candidates.remove("order")
        if "ticket" in candidates and not re.search(r"(?:我要|申请)退款", text):
            return ["ticket"]
        if not candidates and isinstance(request.object, BookObject):
            return [] if task else ["content"]
        if not candidates and isinstance(request.object, OrderObject):
            return [] if task else ["order"]
        if not candidates and re.search(r"《[^》]+》", request.text):
            return [] if task else ["content"]
        if not candidates and task is None:
            fields = request.slots.model_fields_set
            if fields & {"ticketType", "issueDescription"}:
                return ["ticket"]
            if fields & {"paymentNo"}:
                return ["payment"]
            if fields & {"refundNo"}:
                return ["refund_query"]
            if fields & {"refundReason", "refundType", "refundAmount"}:
                return ["refund"]
            if fields & {"timeRange"}:
                return ["playback"]
            if fields & {"bookName", "albumId", "contentType", "keyword"}:
                return ["content"]
            if fields & {"orderNo"} or re.fullmatch(
                r"ORD[A-Za-z0-9_-]{1,61}", text, re.IGNORECASE
            ):
                return ["order"]
        return candidates

    def extract(self, request: MessageRequest, task: dict[str, Any]) -> dict[str, Any]:
        slots = request.slots.model_dump(exclude_none=True)
        text = request.text
        order_match = re.search(
            r"(?i)(?<![A-Z0-9_-])ORD[A-Z0-9_-]{1,61}(?![A-Z0-9_-])|(?:订单号|订单编号)[：: ]*([A-Za-z0-9_-]{1,64})",
            text,
        )
        if order_match:
            slots.setdefault("orderNo", order_match.group(1) or order_match.group(0))
        for prefix, name in ((r"PAY", "paymentNo"), (r"(?:RF|REF)", "refundNo")):
            match = re.search(r"(?i)(?<![A-Z0-9_-])" + prefix + r"[A-Z0-9_-]{2,61}(?![A-Z0-9_-])", text)
            if match:
                slots.setdefault(name, match.group(0))
        for label, name in (("支付流水号", "paymentNo"), ("支付单号", "paymentNo"), ("退款单号", "refundNo")):
            match = re.search(label + r"[：: ]+([A-Za-z0-9_-]{1,64})", text)
            if match:
                slots.setdefault(name, match.group(1))
        for word, kind in (("儿童故事", "children_story"), ("睡前故事", "children_story"), ("童话故事", "children_story"), ("有声书", "audiobook"), ("广播剧", "radio_drama"), ("课程", "course"), ("播客", "podcast"), ("节目", "program")):
            if word in re.sub(r"《[^》]+》", "", text):
                slots.setdefault("contentType", kind)
                break
        book_match = re.search(r"《([^》]{1,255})》", text)
        if book_match:
            slots.setdefault("bookName", book_match.group(1))
        if isinstance(request.object, OrderObject):
            slots["orderNo"] = request.object.orderNo
        if isinstance(request.object, BookObject):
            slots["bookName"] = request.object.bookName
            if request.object.albumId:
                slots["albumId"] = request.object.albumId
        for word, value in (
            ("昨天", "yesterday"),
            ("今天", "today"),
            ("最近七天", "last7days"),
            ("最近7天", "last7days"),
            ("最近", "recent"),
        ):
            if word in text:
                slots.setdefault("timeRange", value)
                break
        for word, value in (("全额", "full"), ("全款", "full"), ("全部退款", "full"), ("整单", "full"),
                            ("部分", "partial")):
            if word in text:
                slots.setdefault("refundType", value)
        for word, value in (
            ("播放", "playback"),
            ("投诉", "complaint"),
            ("账号", "account"),
        ):
            if word in text:
                slots.setdefault("ticketType", value)
        if text == "退款" and self.flows[task["name"]]["action"] == "ticket":
            slots.setdefault("ticketType", "refund")
        if "无订单" in text or text == "没有订单":
            slots["orderNo"] = "无订单"
        for pattern, name in (
            (r"(?:退款原因|原因)[：: ]+(.+)", "refundReason"),
            (r"(?:问题描述|描述)[：: ]+(.+)", "issueDescription"),
            (r"退款金额[：: ]*(\d+(?:\.\d{1,2})?)(?=$|[元，。\s])", "refundAmount"),
            (r"(?:明细\s*(?:ID|id)|orderItemId)[：: ]*(\d+)", "orderItemId"),
        ):
            match = re.search(pattern, text)
            if match:
                slots.setdefault(
                    name,
                    int(match.group(1)) if name == "orderItemId" else match.group(1),
                )
        missing = self.missing(task)
        if text and text not in CONFIRM | CANCEL | RESUME and not request.intent:
            if missing in {"refundReason", "issueDescription"} and not self.detect(
                request, task
            ):
                slots.setdefault(missing, text)
            elif missing == "orderNo" and re.fullmatch(r"[A-Za-z0-9_-]{2,64}", text):
                slots.setdefault("orderNo", text)
            elif missing == "bookName" and not slots and not self.detect(request, None):
                slots["bookName"] = text
        # Slots from unrelated tasks must not contaminate the active workflow.
        allowed = {
            "order": {"orderNo"},
            "payment": {"orderNo", "paymentNo", "timeRange"},
            "refund_query": {"orderNo", "paymentNo", "refundNo", "timeRange"},
            "refund": {
                "orderNo",
                "refundReason",
                "refundType",
                "refundAmount",
                "orderItemId",
            },
            "ticket": {"orderNo", "ticketType", "issueDescription"},
            "playback": {"bookName", "albumId", "timeRange"},
            "content": {"bookName", "albumId", "contentType", "keyword"},
        }.get(self.flows[task["name"]]["action"], set())
        extracted = {key: value for key, value in slots.items() if key in allowed}
        try:
            return SlotInput.model_validate(extracted).model_dump(exclude_none=True)
        except ValidationError as exc:
            raise bad_request(
                "INVALID_SLOT", "提供的信息格式不正确或超过长度限制，请更正后重发"
            ) from exc

    def knowledge_answer(self, text, action="knowledge"):
        return self.gateway.knowledge(text, action)

    def complete(self, state: dict[str, Any], reply: str) -> str:
        task = state["currentTask"]
        if task:
            for name in ("orderNo", "bookName", "albumId"):
                if task["slots"].get(name) and task["slots"][name] != "无订单":
                    state["context"][name] = task["slots"][name]
        state["currentTask"] = (
            state["suspendedTasks"].pop() if state["suspendedTasks"] else None
        )
        if state["currentTask"]:
            reply += (
                "\n已恢复之前的"
                + self.flows[state["currentTask"]["name"]]["label"]
                + "。"
                + self.prompt(state["currentTask"])
            )
        return reply

    def advance(
        self,
        conversation_id: str,
        user_id: int,
        state: dict[str, Any],
        request: MessageRequest,
        trace: list[dict[str, Any]],
    ) -> dict[str, Any]:
        text = request.text
        task = state["currentTask"]
        if text in CANCEL:
            if task is None:
                return {"reply": "当前没有进行中的任务。", "data": None}
            # Do not carry cancelled task slots into a future workflow.
            state["context"] = {}
            state["currentTask"] = None
            return {"reply": self.complete(state, "已取消当前任务。"), "data": None}
        if text in RESUME:
            if task:
                return {"reply": self.prompt(task), "data": None}
            if state["suspendedTasks"]:
                state["currentTask"] = state["suspendedTasks"].pop()
                return {"reply": self.prompt(state["currentTask"]), "data": None}
            return {
                "reply": "当前没有待恢复的任务。可以查询订单、播放记录或申请退款。",
                "data": None,
            }
        candidates = self.detect(request, task)
        trace.append({"stage": "intent", "candidates": candidates})
        if len(candidates) > 1:
            return {
                "reply": "你想先办理哪一项："
                + "、".join(self.flows[name]["label"] for name in candidates)
                + "？",
                "data": {"choices": candidates},
            }
        if candidates and (task is None or candidates[0] != task["name"]):
            if task:
                if len(state["suspendedTasks"]) >= 5:
                    return {
                        "reply": "待处理任务较多，请先完成或取消当前任务。",
                        "data": None,
                    }
                state["suspendedTasks"].append(task)
            name = candidates[0]
            # Only reuse stable query subjects; reasons, types and confirmation never carry over.
            action = self.flows[name]["action"]
            context_fields = {
                "order": ["orderNo"],
                "refund": ["orderNo"],
                "payment": ["orderNo"] if any(w in text for w in ("这单", "这个订单", "该订单", "它")) else [],
                "refund_query": ["orderNo"] if any(w in text for w in ("这单", "这个订单", "该订单", "它")) else [],
                "ticket": [],
                "playback": ["bookName", "albumId"],
            }.get(action, [])
            if action == "playback" and any(
                word in text for word in ("昨天", "今天", "最近")
            ):
                context_fields = []
            if action == "content" and any(
                word in text
                for word in (
                    "多少章",
                    "多少集",
                    "主播是谁",
                    "作者是谁",
                    "讲师是谁",
                    "主持人是谁",
                    "配音",
                    "什么时候更新",
                    "适合人群",
                    "这本",
                    "那本",
                    "它",
                )
            ):
                context_fields = ["bookName", "albumId"]
            subjects = dict(state['context'])
            if task:
                subjects.update({key: value for key, value in task['slots'].items() if key in {'orderNo', 'bookName', 'albumId'}})
            inherited = {
                key: subjects[key]
                for key in context_fields
                if key in subjects
            }
            task = {
                "name": name,
                "slots": inherited,
                "status": "collecting",
                "actionId": uuid4().hex,
                "queryText": text,
            }
            state["currentTask"] = task
        if task is None:
            return {
                "reply": "你好，我可以帮你咨询有声书、广播剧、儿童故事、知识课程、播客和会员，查询订单与播放记录，申请退款或提交工单。请说说你想办理什么。",
                "data": {"choices": list(self.flows)},
            }
        flow = self.flows[task["name"]]
        new_slots = self.extract(request, task)
        changed = any(
            task["slots"].get(key) != value for key, value in new_slots.items()
        )
        if changed:
            if "orderNo" in new_slots and task["slots"].get("orderNo") not in (
                None,
                new_slots["orderNo"],
            ):
                task["slots"] = {}
            if (
                "bookName" in new_slots
                and task["slots"].get("bookName") != new_slots["bookName"]
            ):
                task["slots"].pop("albumId", None)
            task["slots"].update(new_slots)
            task["status"] = "collecting"
            task["actionId"] = uuid4().hex
            task.pop("preview", None)
        missing = self.missing(task)
        trace.append({"stage": "flow", "task": task["name"], "missing": missing})
        if missing:
            return {"reply": self.prompt(task), "data": None}
        action = flow["action"]
        if flow.get("write"):
            if (
                text in CONFIRM
                and task["status"] == "awaiting_confirmation"
                and not changed
            ):
                result = self.gateway.write(
                    action, task["slots"], task.get("preview", {}), user_id,
                    action_id=task["actionId"],
                )
                result = dict(result)
                result["reply"] = self.complete(state, result["reply"])
                trace.append({"stage": "action", "name": action, "status": "submitted"})
                return result
            if action == "refund":
                task["preview"] = self.gateway.prepare_refund(task["slots"], user_id)
                amount = sum(
                    Decimal(item["refundAmount"]) for item in task["preview"]["items"]
                )
                summary = f"订单 {task['slots']['orderNo']}，退款类型 {task['slots']['refundType']}，申请金额 {amount}，原因：{task['slots']['refundReason']}。"
            else:
                self.gateway.prepare_ticket(task["slots"], user_id)
                summary = f"工单类型 {task['slots']['ticketType']}，关联订单 {task['slots']['orderNo']}，问题：{task['slots']['issueDescription']}。"
            task["status"] = "awaiting_confirmation"
            return {
                "reply": summary + "\n" + self.prompt(task),
                "data": task.get("preview"),
            }
        query = task.get("queryText", text)
        result = (
            self.knowledge_answer(query, action)
            if action in {"faq", "knowledge"}
            else self.gateway.read(action, task["slots"], query, user_id)
        )
        result["reply"] = self.complete(state, result["reply"])
        trace.append({"stage": "action", "name": action, "status": "completed"})
        return result

