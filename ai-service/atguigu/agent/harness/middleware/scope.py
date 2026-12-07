"""

职责：裁剪工具
"""
from typing import Callable, Awaitable

from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse

from atguigu.agent.harness.rule.skill import SKILL_CATALOG
from atguigu.agent.harness.run.context import AgentRunContext
from atguigu.agent.llm.output import AgentOutput


class SkillScopeMiddleware(AgentMiddleware[AgentRunContext, AgentOutput]):

    async def awrap_model_call(
            self,
            request: ModelRequest[AgentRunContext],
            handler: Callable[[ModelRequest[AgentRunContext]], Awaitable[ModelResponse[AgentOutput]]],
    ) -> ModelResponse[AgentOutput]:
        """
        参数： request：Agent调用模型的请求对象
        (model:获取调用模型实例，messages：发送给模型的所有消息，system_message：系统提示词，tool_choice：选择的工具信息。tools：agent手上的工具对象
        response_format:指定的结构话输出对象(读写)
        state: Agent的状态，state上下文
        runtime：Agent运行时，context上下文
        model_settings:dict[str,Any]
        )
        handler：处理器：环绕零界点：函数（参数：ModelRequest）返回值：异步 ModelResponse
        """
        # 调用模型之前的增强

        allow_tool_name = ["load_skill"]
        skill_code = request.state.get('skill_code')
        if skill_code is not None:
            skill_definition = SKILL_CATALOG.get_skill_definition(skill_code)
            allow_tool_name.extend(skill_definition.tools)  # 把当前领域下的工具名放进去  （必须要放load_skill，多领域问题无法解决）

        # 留下load_skill工具对象
        allow_tool = [agent_tool for agent_tool in request.tools if agent_tool.name in allow_tool_name]

        #  request.override(tools=自己指定的)
        return await handler(
            request.override(tools=allow_tool, model_settings={"parallel_tool_calls": False}))  # Agent调用LLM的一次请求
