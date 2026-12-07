import json

import time
from typing import Callable, Any, Awaitable

from langgraph.prebuilt import ToolRuntime
from pydantic import BaseModel

from atguigu.agent.harness.run.context import AgentRunContext
from atguigu.app.models.models import AgentToolCall
from atguigu.infrastructure.db import async_session_factory


class ToolResult(BaseModel):
    """
    职责：定义统一的结果对象
    """
    success: bool  # False   True
    code: str  # ok  各种业务对应的失败码
    message: str  # 业务成功消息提示    业务失败的消息提示
    data: Any | None = None  # dict[str,Any]    list[dict[str,Any]]


class ToolExecutor:

    async def execute_tool(self,
                           runtime: ToolRuntime[AgentRunContext],
                           tool_name: str,
                           tool_arguments: dict[str, Any],
                           operate: Callable[[], Awaitable[dict[str, Any]]]):
        """
        职责：真正调用电商服务各个接口，发起请求，获取数据
        1. 调用电商服务接口
        2. 统一数据格式ToolResult
        3. 保存工具调用结果到agent_tool_calls表中
        4. 返回数据
        """

        start_time = time.perf_counter()
        try:
            # 1. 调用电商服务接口
            result: dict[str, Any] = await operate()
            # 2. 转换数据模型
            tool_result = ToolResult.model_validate(result)
            # i = 1 / 0
        except Exception as exc:
            # 对工具调用失败，异常处理机制，捕获不抛出，抛出会导致本轮Agent推理结束。【异常转异】
            # 多问题局部容错
            # 用户问题：我的订单到哪里了，以及你们平台的退款政策是什么。   # get_order工具（暂时无法查询到信息）    search_knowledge
            tool_result = ToolResult(
                success=False,
                code="TOOL_CALL_FAILED",
                message=f"工具调用失败，暂时无法获取到可信的业务事实数据，异常原因{str(exc)}"
            )

        # 3. 存储agent_tool_calls表
        await self._save_tool_result(runtime.context.trace_id,
                                     runtime.tool_call_id,
                                     tool_name,
                                     tool_arguments,
                                     tool_result,
                                     start_time
                                     )

        # 4. 返回工具调用后的结果(dumps/loads  dump/load)
        return json.dumps(tool_result.model_dump(), ensure_ascii=False)

    async def _save_tool_result(self,
                                trace_id: str,
                                tool_call_id: str,
                                tool_name: str,
                                tool_arguments: dict[str, Any],
                                tool_result: ToolResult,
                                start_time: float
                                ):
        """
        职责：保存工具调用的结果到agent_tool_calls表
        1. 未来监控平台检测
        2. 作为校验的实时依据（明天一直在用的）
        """

        async with  async_session_factory() as session:
            agent_tool_call = AgentToolCall(
                trace_id=trace_id,
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                arguments=tool_arguments,
                result=tool_result.model_dump(),
                success=tool_result.success,
                latency_ms=int((time.perf_counter() - start_time) * 1000),
            )

            session.add(agent_tool_call)

            await session.commit()


tool_executor = ToolExecutor()
