"""
create_agent 的 context 与 state：
- context：调用时从外部传入，运行期间只读（如当前用户）
- state：运行期间可以被工具修改，但必须通过返回 Command 修改


ToolRuntime 是 LangChain 自动传给工具的运行时环境：
通过它，工具能读到外部传入的 context、当前的 state，以及本次调用的 tool_call_id。
它不出现在工具参数里，模型看不到，也不用填。
"""
from dataclasses import dataclass

from langchain.agents import AgentState, create_agent
from langchain.tools import ToolRuntime, tool
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import Command

from atguigu.agent.llm.adapter import get_deepseek_model_client


@dataclass
class UserContext:
    user_id: str


class UserState(AgentState):
    order_id: str



# @tool
# def get_order(order_id: str, runtime: ToolRuntime[UserContext, UserState]) -> str:
#     """选中用户要查询的订单"""
#     # 直接修改 runtime.state，不会写回 state
#     runtime.state["order_id"] = order_id
#     print("xxxxx")
#     return f"已选中订单 {order_id}"




@tool
def get_order(order_id: str, runtime: ToolRuntime[UserContext, UserState]) -> Command:
    """选中用户要查询的订单"""
    # 错误写法：直接修改 runtime.state，不会写回 state
    print("xxxx")
    return Command(
        update={
            "order_id": order_id,
            "messages": [ToolMessage(f"已选中订单{order_id}", tool_call_id=runtime.tool_call_id)]
        }
    )




@tool
def get_order_status(runtime: ToolRuntime[UserContext, UserState]) -> str:
    """查询已选中订单的状态"""
    # 读 context 和 state
    user_id = runtime.context.user_id
    order_id = runtime.state.get("order_id")
    print(f"[get_order_status] context.user_id={user_id}，state.order_id={order_id}")
    return f"用户 {user_id} 的订单 {order_id} 状态：已发货"


def main_test():
    agent = create_agent(  # type:ignore
        model=get_deepseek_model_client(),
        tools=[get_order, get_order_status],
        system_prompt="先调用 get_order 选中订单，再调用 get_order_status 查询状态",
        context_schema=UserContext,
        state_schema=UserState
    )
    result = agent.invoke(
        {"messages": [HumanMessage("帮我查一下订单 ORDER_001 的状态")]},  # type:ignore
        context=UserContext(user_id="USER_001")  # type:ignore
    )
    print(result.keys())
    print("最终回复：", result["messages"][-1].content)

if __name__ == '__main__':
    main_test()














