from typing import TypedDict, Annotated
import operator
from langgraph.graph import START, StateGraph


class State(TypedDict):
    some_key: Annotated[list, operator.add]


def node(state: State):
    return {"some_key": ["some_string_value"]}


def other_node(state: State):
    return {"some_key": ["some_string_value"]}


builder = StateGraph(State)
builder.add_node(node)
builder.add_node(other_node)
builder.add_edge(START, "node")
builder.add_edge(START, "other_node")
graph = builder.compile()

state = graph.invoke({})
print(state)   # {'some_key': ['some_string_value', 'some_string_value']}

