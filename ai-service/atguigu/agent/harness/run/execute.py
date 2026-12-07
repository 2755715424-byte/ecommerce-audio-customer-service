import logging
import time

from typing import Any

from langchain_core.callbacks import UsageMetadataCallbackHandler
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status
from langchain_core.messages import BaseMessage, SystemMessage, AIMessage

from atguigu.agent.harness.validator.errors import ValidatedAgentOutputError
from atguigu.agent.harness.validator.jev import check_input
from atguigu.agent.harness.validator.validator import Validator, build_result
from atguigu.app.models.enums import AgentTraceStatus, ReplyType
from atguigu.app.models.models import AgentTrace
from atguigu.app.schemas import AgentRunRequest
from atguigu.common.settings import get_settings
from atguigu.agent.harness.run.context import build_message_context, AgentRunContext

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class AgentExecute:
    """
    Agent执行器（Agent执行的核心大组件）
    """

    def __init__(self,
                 session: AsyncSession,
                 *,
                 agent: Any
                 ):
        self.settings = get_settings()
        self._session = session
        self._agent = agent
        self._validator = Validator(session)

    async def start_run(self,
                        payload: AgentRunRequest,
                        access_token: str,
                        ) -> dict[str, Any]:
        """
        职责：
        1. IO 操作    self._session
        2. 计算操作    self._agent
        存算分离
        返回值类型是一个字典，其次给调用方customer-service使用
        """

        # 1. 实例化AgentTraces对象
        agent_traces = AgentTrace(
            conversation_id=payload.conversation_id,
            status=AgentTraceStatus.RUNNING,  # 初始状态
            model_name=self.settings.llm_model,  # 初始主模型名字
            prompt_version=self.settings.prompt_version,
        )

        # 2. 加入到数据库
        self._session.add(agent_traces)

        # 3. 提交(为什么提交提交) 目的是为了Agent 运行期间 监控平台也能看到处于运行状态的Agent轨迹
        await self._session.commit()

        # 4. 调用Agent(5s)
        start_time = time.perf_counter()
        try:
            ai_result: dict[str, Any] = await self._invoke_agent(payload, agent_traces, access_token)
        except Exception as exc:
            logger.exception(f"AI 智能体执行出错，异常原因：%s", str(exc))
            agent_traces.status = AgentTraceStatus.FAILED
            agent_traces.result = {"text": f"AI 智能体出错，异常原因:{str(exc)}"}
            agent_traces.latency_ms = int((time.perf_counter() - start_time) * 1000)
            await self._session.commit()  # 刷盘
            raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                                detail="AI 智能体调用失败")  # 让customer触发重试机制

        # 5. 修改Agent运行状态
        agent_traces.status = AgentTraceStatus.COMPLETED
        agent_traces.result = ai_result
        agent_traces.latency_ms = int((time.perf_counter() - start_time) * 1000)

        await self._session.commit()

        # 6. 返回智能体的结果
        return ai_result

    async def _invoke_agent(self,
                            payload: AgentRunRequest,
                            agent_traces: AgentTrace,
                            access_token: str,
                            ) -> dict[str, Any]:
        """
        职责：计算推理(调用LLM 异步调用)
        """
        if self.settings.business_domain == "audio":
            from atguigu.agent.audio.runner import execute_audio
            return await execute_audio(payload, access_token, agent_traces, self._session)

        # 实例化回调处理器
        callback_handler = UsageMetadataCallbackHandler()

        # 1. 构建Agent运行时上下文
        try:

            # Jev 前置检查：识别转人工/愤怒情绪，并预选技能
            need_handoff, skill_code, jev_input_tokens, jev_output_tokens = await check_input(payload.message)
            if need_handoff:
                return build_result(
                    ReplyType.REQUEST_HANDOFF,
                    text="已收到您的诉求，正在为您转接人工客服优先处理，请稍候。",
                    handoff_summary="用户要求转接人工客服或情绪较为焦急，请人工客服优先介入处理。"
                )

            # 1.1 只读context上下文
            context = AgentRunContext(
                access_token=access_token,
                trace_id=agent_traces.id
            )
            # 1.2 构建消息上下文
            message_context: list[BaseMessage] = build_message_context(payload,skill_code)

            # 1.3 Agent推理计算(带纠错重试)
            for attempt in range(self.settings.agent_max_attempts):
                # a) 调用Agent
                state_result: dict[str, Any] = await self._agent.ainvoke(
                    {"messages": message_context, "skill_code": skill_code},
                    context=context,
                    config={"callbacks": [callback_handler]})

                # 更新模型的名字
                self._actual_model_name(agent_traces, state_result['messages'])
                try:
                    # b) 校验器校验
                    return await self._validator.validate_agent_output(
                        agent_output=state_result['structured_response'],
                        trace_id=agent_traces.id,
                        skill_code=state_result.get('skill_code')
                    )
                # c) 纠错重试
                except  ValidatedAgentOutputError as exc:
                    # c.1 最后一次重试失败，将错误抛出去，触发调用方重试
                    if attempt == self.settings.agent_max_attempts - 1:
                        raise exc  # 触发customer-service的重试策略
                    # c.2 获取上一次运行的状态中skill_code
                    skill_code = state_result.get('skill_code')  # skill_code重新重新获取上一次

                    # c.3 获取上一次运行中的消息结果
                    message_context = [
                        *state_result['messages'],
                        SystemMessage(content=f"上一次回复未通过校验：{exc}，请修正后重新回复。")
                    ]
        # 2. 收集token用量
        finally:
            input_tokens, output_tokens = self._summary_tokens(callback_handler)
            agent_traces.input_tokens = input_tokens
            agent_traces.output_tokens = output_tokens

    def _summary_tokens(self, callback_handler: UsageMetadataCallbackHandler) -> tuple[int, int]:
        """
        职责： 获取Agent推理任务时用到所有模型的token用量
        """

        all_model_tokens = list(callback_handler.usage_metadata.values())

        input_tokens = sum(model_token.get('input_tokens', 0) for model_token in all_model_tokens)
        output_tokens = sum(model_token.get('output_tokens', 0) for model_token in all_model_tokens)

        return input_tokens, output_tokens

    def _actual_model_name(self, agent_traces: AgentTrace, messages: list[BaseMessage]):
        """
        ToolMessage对象接收工具执行后的结果------>给LLM
        AIMessage对象在消息列表中间位置（只要不是最后一条AIMessage），都是用来承接LLM给的工具指令的信息------>给Agent
        """

        for message in reversed(messages):
            # 最后一条AIMessage对象
            if isinstance(message, AIMessage):
                actual_model_name = message.response_metadata.get('model_name')
                agent_traces.model_name = actual_model_name
                break
