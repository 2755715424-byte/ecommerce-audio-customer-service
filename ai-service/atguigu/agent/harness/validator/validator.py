from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from atguigu.agent.harness.tools.catelog import TOOL_CATALOG, ToolCategory
from atguigu.agent.harness.validator.action import validate_action
from atguigu.agent.harness.validator.answer import validate_answer
from atguigu.agent.harness.validator.errors import ValidatedAgentOutputError
from atguigu.agent.harness.validator.jev import check_output
from atguigu.agent.llm.output import AgentOutput
from atguigu.app.models.enums import ReplyType
from atguigu.app.models.models import AgentToolCall

BUSINESS_FAILURE_MESSAGE = "暂时无法查询到可靠的订单、商品、物流或售后信息，请您稍后重试，或直接发送“转人工”由人工客服为您处理。"




class Validator:

    def __init__(self, session: AsyncSession):
        self._session = session

    """
    主的校验器
    校验目的：1.保证用户的读操作，看到结果可信。2.保证用户的写操作，去到的位置要准确。操作放心。
    校验目标：AgentOutput对象里面的一些内容
    校验结果：校验成功，直接构建五个字段的字典，返回。如果校验失败，抛出自定义的异常，并且说明具体异常原因，让Agent根据具体异常做纠错重试。
    校验位置：Agent执行器调用校验方式。
    """

    async def validate_agent_output(self,
                                    agent_output: AgentOutput,
                                    trace_id: str,
                                    skill_code: str | None = None
                                    ) -> dict[str, Any]:

        # 1. 先获取四种具体的回复类型(有的回复需要校验，有的不需要)
        reply_type = agent_output.reply_type

        # 2. 获取校验器要检验的事实依据
        stmt = select(AgentToolCall).where(AgentToolCall.trace_id == trace_id).order_by(AgentToolCall.created_at)
        tool_call_records = list((await self._session.scalars(stmt)).all())

        # 3. 回复类型分流
        # 3.1 回复类型是直接输出的答案(虽然在提示词中要求基于可信依据，但是害怕没有根据可信的依据，给答案)
        if reply_type == ReplyType.ANSWER:
            #  狠狠的校验(有事实依据的回复或者日常寒暄)

            # ① 校验skill-tools闭环
            if skill_code is not None and not tool_call_records:
                raise ValidatedAgentOutputError(
                    f"已加载技能{skill_code}，但是没有调用工具查询获取回复结果，请调用工具查询")

            # ②：工具筛选（获取所有业务类型的工具）
            bs_tool_calls = [tool_call_record
                             for tool_call_record in tool_call_records if
                             TOOL_CATALOG.get_tool_category(tool_call_record.tool_name) == ToolCategory.BUSINESS]

            # ③ 知识检索工具，不参与检验【直接放过去】，参与校验的只是业务类型的工具
            if tool_call_records and not bs_tool_calls:
                return build_result(ReplyType.ANSWER, text=agent_output.text)

            # ④：过滤调用成功的业务工具(不能基于success字段判断：false有两种情况：情况1：调用电商接口成功了，但是没有对应的数据（可信的事实）。 情况2：调用电商接口失败了)
            successful_bs_tool_calls = [bs_tool_call for bs_tool_call in bs_tool_calls if
                                        bs_tool_call.result['code'] != "TOOL_CALL_FAILED"]

            # ⑤：所有的业务工具都调用失败了，主动触发降级回复
            if bs_tool_calls and not successful_bs_tool_calls:
                return build_result(ReplyType.DECLINE, text=BUSINESS_FAILURE_MESSAGE)

            # ⑥：事实校验(读)
            validate_answer(agent_output.text, successful_bs_tool_calls)

            # Jev 语义护栏校验answer
            await check_output(agent_output.text, successful_bs_tool_calls)

            # ⑦：动作校验(写)
            page_action = validate_action(agent_output.page_action, successful_bs_tool_calls)

            # ⑧：最终返回
            return build_result(ReplyType.ANSWER, text=agent_output.text, page_action=page_action)

        # 3.2 回复类型是转人工请求
        if reply_type == ReplyType.REQUEST_HANDOFF:
            #  检验很弱，校验转人工的摘要是否有
            # a) 转人工的摘要不存在
            if agent_output.handoff_summary is None:
                raise ValidatedAgentOutputError(f"请求转人工必须提供 handoff_summary")

            # b) 转人工请求存在面向人工客服的摘要
            return build_result(ReplyType.REQUEST_HANDOFF, agent_output.text,
                                handoff_summary=agent_output.handoff_summary)

        # 3.3 回复类型是意图澄清
        if reply_type == ReplyType.CLARIFY:
            # 不用校验，构建澄清选项列表卡
            choices = _build_clarify_choices(tool_call_records)
            return build_result(ReplyType.CLARIFY, text=agent_output.text, choices=choices)

        # 3.4 回复类型是拒绝(兜底的降级文案)
        return build_result(ReplyType.DECLINE, agent_output.text)


def _build_clarify_choices(tool_calls: list[AgentToolCall]) -> list[dict[str, Any]] | None:
    for tool_call in tool_calls:
        if tool_call.tool_name == "list_orders" and tool_call.success == True:
            return [
                {
                    "object_type": "order",
                    "object_id": order["id"],
                    "label": f"{order['id']} · {'、'.join(item['product_name'] for item in order['items'])}",
                    "description": f"¥{order['total_amount']} · {order['status_label']}",
                }
                for order in tool_call.result['data'][:5]
            ]
    return None


def build_result(
        reply_type: ReplyType,
        text: str,
        *,
        handoff_summary: str | None = None,
        choices: list[dict[str, Any]] | None = None,
        page_action: dict[str, Any] | None = None

) -> dict[str, Any]:
    """
    职责：AgentOutput不会给customer-service,字典结构
    """
    return {
        "reply_type": reply_type,
        "text": text,
        "summary": handoff_summary,
        "choices": choices,
        "page_action": page_action

    }
