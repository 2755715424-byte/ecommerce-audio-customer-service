"""听书领域扩展，复用课程 AgentExecute、模型适配器、Jev 和运行审计。"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import time
from typing import Any
from uuid import uuid4

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from typesafe_sdk import Choice, Noul

from atguigu.agent.audio.flows import AudioFlowManager, AppError, CANCEL, RESUME
from atguigu.agent.audio.models import MessageRequest
from atguigu.agent.llm.adapter import get_deepseek_model_client, get_qwen_model_client, get_jev_client
from atguigu.app.models.models import AgentToolCall
from atguigu.agent.audio.retrieval import search_sources
from atguigu.common.settings import get_settings

logger = logging.getLogger(__name__)
HUMAN = re.compile(r"(转|找|我要|请|呼叫)人工|人工客服|人工服务")


def restore_state(history):
    for message in reversed(history):
        state = (message.get("content") or {}).get("audio_state")
        if message.get("role") == "AI" and isinstance(state, dict):
            return copy.deepcopy(state)
    return {"currentTask": None, "suspendedTasks": [], "context": {}}


def parse_message(payload):
    text = "\n".join(str(m.get("content", {}).get("text") or m.get("content", {}).get("query_text") or "") for m in payload.message).strip()
    parts=text.splitlines()
    if parts and all(p == parts[0] for p in parts) and parts[0] in CANCEL | RESUME | {"确认", "确认提交", "提交", "是的", "确定"}:
        text=parts[0]
    values = {"messageId": payload.turn_id or "turn", "text": text}
    for message in payload.message:
        content = message.get("content") or {}
        # 前端业务卡片有两种常见结构：object_type/object_id，以及 type/orderNo|bookName。
        # 纯对象消息没有 text，必须在这里转为 object，否则会被判成“业务对象格式不正确”。
        object_type = content.get("object_type") or (content.get("type") if message.get("type") == "object" else None)
        if object_type == "order":
            order_no = content.get("orderNo") or content.get("object_id")
            if order_no:
                values["object"] = {"type": "order", "orderNo": str(order_no)}
        if object_type in {"book", "product"}:
            album_id = content.get("albumId") or content.get("object_id")
            book_name = content.get("bookName") or content.get("book_name") or album_id
            if book_name:
                entry = {"type": "book", "bookName": str(book_name)}
                if album_id:
                    entry["albumId"] = int(album_id)
                values["object"] = entry
        for key in ("slots", "intent"):
            if content.get(key):
                values[key] = content[key]
    return MessageRequest.model_validate(values)


class Gateway:
    def __init__(self, token, trace, hits):
        self.token, self.trace, self.hits = token, trace, hits
        self.calls = []
        self.settings = get_settings()

    def invoke(self, action, **values):
        started = time.perf_counter()
        arguments = {"action": action, **values}
        try:
            response = httpx.post(self.settings.ecommerce_base_url.removesuffix("/api/v1") + "/internal/v1/audio/tools",
                headers={"Authorization": "Bearer " + self.token, "X-Internal-Service-Token": self.settings.internal_service_token},
                json=arguments, timeout=20, trust_env=False)
            body = response.json()
            if not response.is_success:
                body = {"success": False, "code": body.get("code", "BUSINESS_ERROR"),
                        "message": body.get("message") or str(body.get("detail", "听书业务处理失败"))}
        except (httpx.HTTPError, ValueError):
            body = {"success": False, "code": "UPSTREAM_UNAVAILABLE", "message": "听书业务服务暂时不可用，请查询办理记录或转人工核实"}
        self.calls.append(AgentToolCall(trace_id=self.trace.id, tool_call_id="call_" + uuid4().hex,
            tool_name="audio_" + action, arguments=arguments, result=body, success=bool(body.get("success")),
            latency_ms=int((time.perf_counter()-started)*1000)))
        if not body.get("success"):
            raise AppError(body.get("code", "BUSINESS_ERROR"), body.get("message", "业务查询失败"))
        return body["data"]

    def read(self, action, slots, text, user_id):
        return self.invoke(action, mode="read", slots=slots, text=text)

    def prepare_refund(self, slots, user_id):
        return self.invoke("refund", mode="preview", slots=slots)["preview"]

    def prepare_ticket(self, slots, user_id):
        return self.invoke("ticket", mode="preview", slots=slots)["preview"]

    def write(self, action, slots, preview, user_id, action_id):
        return self.invoke(action, mode="commit", slots=slots, preview=preview, action_id=action_id)

    def knowledge(self, text, action='knowledge'):
        hits = self.hits
        if not hits:
            return {"reply":"知识库暂无相关规则，正在为您转接人工客服核实。", "data":{"sources":[]},
                    "handoff_summary":"听书规则需人工核实："+text[:100]}
        chosen = hits[:1] if hits[0]['kind'] == 'faq' else hits[:2]
        demo = '以下仅为实训演示资料，尚未配置正式平台政策。\n' if any(h['is_demo'] for h in chosen) else ''
        return {'reply': demo + '\n\n'.join(f"根据《{h['source']}》（{'FAQ' if h['kind']=='faq' else '知识库'}）：{h['content']}" for h in chosen),
                'data': {'sources': chosen, 'retrieval': chosen[0]['kind']}}


async def model_text(messages, trace):
    settings=get_settings()
    if not settings.llm_api_key:
        return None
    candidates=[(get_deepseek_model_client,settings.llm_model)]
    # 主备配置完全相同（同一 key、同一 base、同一模型）时只试一次，避免重复 401。
    if (settings.llm_fallback_api_key, settings.llm_fallback_base_url, settings.llm_fallback_model) != (
        settings.llm_api_key, settings.llm_base_url, settings.llm_model
    ):
        candidates.append((get_qwen_model_client,settings.llm_fallback_model))
    for factory, name in candidates:
        try:
            result=await factory().ainvoke(messages)
            usage=result.usage_metadata or {}
            trace.input_tokens += usage.get("input_tokens",0)
            trace.output_tokens += usage.get("output_tokens",0)
            trace.model_name=name
            return result.content if isinstance(result.content,str) else None
        except Exception as exc:
            logger.warning("听书回复模型暂不可用 (%s): %s",type(exc).__name__, str(exc)[:220])
    return None


async def jev_route(message, manager, state, trace):
    settings=get_settings()
    if not settings.typesafe_api_key:
        return None,False
    try:
        async def query():
            async with get_jev_client() as client:
                return await client.system_one(state={"message":message.model_dump(),"currentTask":state["currentTask"]},questions={
                    "skill":Choice(instructions="听书用户本轮明确希望办理的业务；槽位补充或确认应保持当前任务。",criteria={**{k:f["label"] for k,f in manager.flows.items()},"continue":"继续当前任务/确认/取消","chitchat":"寒暄","clarify":"信息模糊需澄清"}),
                    "handoff":Noul(instructions="用户明确要求人工客服，或存在需要人工仲裁的严重交易争议")})
        response=await asyncio.wait_for(query(),timeout=12)
        trace.input_tokens += response.usage.input_tokens
        trace.output_tokens += response.usage.output_tokens
        trace.model_name=settings.typesafe_model
        return response.choices["skill"].choice,response.nouls["handoff"].noul>=0.8
    except Exception as exc:
        logger.warning("Jev 听书路由不可用，使用本地业务规则 (%s)",type(exc).__name__)
        return None,False


async def check_generated(answer, evidence, trace):
    """沿用 Jev 语义护栏；写操作结果始终由确定性业务回执生成。"""
    if not get_settings().typesafe_api_key:
        return False
    try:
        async def query():
            async with get_jev_client() as client:
                return await client.system_one(state={"reply":answer,"evidence":evidence},questions={
                    "consistent":Noul(instructions="回复中的内容、金额、日期、章节、会员与政策事实均有证据支持，没有编造办理结果或承诺")})
        response=await asyncio.wait_for(query(),timeout=12)
        trace.input_tokens+=response.usage.input_tokens
        trace.output_tokens+=response.usage.output_tokens
        return response.nouls["consistent"].noul>=0.8
    except Exception:
        return False


async def knowledge_hits(session, text):
    return await search_sources(session, text, 'knowledge')


async def retrieve(session, text, intent, trace):
    calls = []
    # 制度问答先查 FAQ；通用指南先查文档。无匹配再查另一种来源。
    for kind in (('faq', 'knowledge') if intent == 'faq' else ('knowledge', 'faq')):
        started = time.perf_counter()
        hits = await search_sources(session, text, kind)
        calls.append(AgentToolCall(trace_id=trace.id, tool_call_id='call_' + uuid4().hex,
            tool_name='search_' + kind, arguments={'query': text}, result={'success': True, 'matched': bool(hits), 'data': hits},
            success=True, latency_ms=int((time.perf_counter() - started) * 1000)))
        if hits:
            return hits, calls
    return [], calls


async def execute_audio(payload,token,trace,session):
    trace.model_name="rules"
    state=copy.deepcopy(payload.audio_state) if payload.audio_state is not None else restore_state(payload.history)
    try:
        message=parse_message(payload)
    except (ValueError,TypeError):
        return {"reply_type":"ANSWER","text":"业务对象或信息格式不正确，请重新选择订单或书籍。","clarify":True,"audio_state":state}
    if HUMAN.search(message.text):
        return {"reply_type":"REQUEST_HANDOFF","text":"正在为您安排人工客服，请稍候。","summary":"听书用户主动请求人工："+message.text[:100],"audio_state":state}
    manager=AudioFlowManager()
    candidates=manager.detect(message,state["currentTask"])
    intent_source="rule"
    route=None
    hits, retrieval_calls = [], []
    if not candidates and state['currentTask'] is None and message.text not in CANCEL | RESUME:
        hits, retrieval_calls = await retrieve(session, message.text, 'faq', trace)
        if hits:
            message.intent = hits[0]['kind']
            candidates = [message.intent]
            intent_source = 'retrieval'
    # 明确任务与槽位按规则可靠执行；含糊消息交给原 Jev 做语义识别。
    if not candidates and state["currentTask"] is None and message.text not in CANCEL|RESUME:
        route,handoff=await jev_route(message,manager,state,trace)
        if handoff:
            return {"reply_type":"REQUEST_HANDOFF","text":"您的问题需要人工进一步处理，正在转接。","summary":"听书业务争议需人工核实："+message.text[:100],"audio_state":state}
        if route in manager.flows:
            message.intent=route
            candidates=[route]
            intent_source="jev"
    if not candidates and state["currentTask"] is None and message.text not in CANCEL|RESUME:
        if any(w in message.text.lower() for w in ("你好","您好","谢谢","感谢","再见","你是谁","hello","hi")) or route=="chitchat":
            fallback="您好，我是听书平台客服小二，可以帮您查询听书内容、会员、订单、收听进度，办理退款或工单，也可以转人工。"
            answer=await model_text([SystemMessage(content="你是听书平台客服小二，简洁友好地回应寒暄。可介绍内容、会员、订单、播放记录、退款、工单与转人工能力，不编造业务数据或政策。"),HumanMessage(content=message.text)],trace)
            return {"reply_type":"ANSWER","text":answer or fallback,"track":"chitchat","audio_state":state}
        return {"reply_type":"ANSWER","text":"您想咨询听书内容、会员、订单、播放记录，还是办理退款或工单？请补充具体问题，也可以转人工。","clarify":True,"audio_state":state}
    if not hits and len(candidates) == 1 and candidates[0] in {'faq', 'knowledge'}:
        hits, retrieval_calls = await retrieve(session, message.text, candidates[0], trace)
    gateway=Gateway(token,trace,hits)
    gateway.calls.extend(retrieval_calls)
    manager.gateway=gateway
    steps=[]
    # 意图在 advance 前确定：提交成功后 currentTask 会被清空，事后再取会退化成 clarify。
    active_intent = candidates[0] if len(candidates) == 1 else (state["currentTask"] or {}).get("name")
    try:
        result=await asyncio.to_thread(manager.advance,payload.conversation_id,0,state,message,steps)
    except AppError as exc:
        result={"reply":exc.message+"。任务信息已保留，您可以更正信息、查询办理记录或转人工。","errorCode":exc.code}
        steps.append({"stage":"action","status":"failed","code":exc.code})
    session.add_all(gateway.calls)
    intent=active_intent or "clarify"
    # 事实答案以业务模板为准，模型润色通过原 Jev 护栏才采用。
    if (intent == 'content' or (intent == 'knowledge' and not any(hit.get('is_demo') for hit in hits))) and not result.get("handoff_summary") and not result.get("errorCode"):
        evidence=result.get("data") or {}
        # 内容咨询只有专辑数据，没有知识文件名；只让模型保留书名，避免它编出“《来源文件名：证据》”。
        instruction=("你是听书平台客服。只依据证据回答，保留书名，不要编造来源文件名、作者、评分、日期或更新频率。"
                     if intent == 'content' else
                     "你是听书平台客服。只依据证据回答，保留书名和来源文件名，不要编造事实、更新日期、政策、时限或操作成功。")
        answer=await model_text([SystemMessage(content=instruction),HumanMessage(content=message.text+"\n证据："+json.dumps({"answer":result["reply"],"data":evidence},ensure_ascii=False))],trace)
        if answer and await check_generated(answer,evidence,trace):
            result["reply"]=answer
    task=state["currentTask"]
    response={"reply_type":"REQUEST_HANDOFF" if result.get("handoff_summary") else "ANSWER","text":result["reply"],
        "audio_state":state,"trace":steps,"track":intent if intent in {'knowledge','faq'} else 'task',"intent":intent,"intent_source":intent_source,
        "flow":{"flow_id":task["name"],"slots":task["slots"],"status":task["status"]} if task else {"status":"done"}}
    if result.get("handoff_summary"):
        response["summary"]=result["handoff_summary"][:200]
    for key in ("data","errorCode"):
        if key in result:
            response[key]=result[key]
    return response
