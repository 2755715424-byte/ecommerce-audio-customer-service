"""
同一步内两个节点同时更新同一个没有 reducer 的字段
官网：https://docs.langchain.com/oss/python/langgraph/errors/INVALID_CONCURRENT_GRAPH_UPDATE
"""
from typing import  NotRequired

from langchain.agents import AgentState
from langgraph.graph import START, StateGraph

class State(AgentState):
    skill_code: NotRequired[str]


def load_logistics(state: State):
    return {"skill_code": "logistics_service"}


def load_policy(state: State):
    return {"skill_code": "policy_service"}


builder = StateGraph(State)
builder.add_node(load_logistics)
builder.add_node(load_policy)
builder.add_edge(START, "load_logistics")
builder.add_edge(START, "load_policy")
graph = builder.compile()

result = graph.invoke({})
print(result)
