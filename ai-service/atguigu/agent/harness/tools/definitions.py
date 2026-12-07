from langchain_core.tools import tool
from langchain.tools import ToolRuntime
from langchain.messages import ToolMessage
from typing import Annotated

from langgraph.types import Command

from atguigu.agent.harness.rule.skill import SKILL_CATALOG
from atguigu.agent.harness.run.context import AgentRunContext
from atguigu.app.services.admin import search_kb
from atguigu.common.utils import normalized_resource_id
from atguigu.infrastructure.client import EcommerceClient
from atguigu.agent.harness.tools.executor import tool_executor


@tool
async def search_products(
        query: Annotated[str, "商品名称、类别、规格或用户描述的购买需求"],
        runtime: ToolRuntime[AgentRunContext]
) -> str:
    """
    根据用户需求搜索当前在售商品。
    用户询问某类商品、商品名称，但没有明确商品编号时调用。
    返回匹配商品的名称、类别、价格、库存、状态、描述和规格。
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 构建请求参数:固定格式是字典
    tool_params = {"query": query}

    # 3. 调用工具执行器，返回结果[给LLM看]  ToolMessage(content=工具的结果)
    return await tool_executor.execute_tool(runtime,
                                            "search_products",
                                            tool_params,
                                            lambda: ecommerce_client.get_json("/products", query_params=tool_params))


@tool
async def get_product(
        product_id: Annotated[str, "用户明确提供商品编号或商品搜索结果返回的商品编号，例如 PRODUCT_001"],
        runtime: ToolRuntime[AgentRunContext]
) -> str:
    """
    查询一个商品的名称、价格、实时库存、销售状态、描述和规格。
    用户已经明确商品编号，并询问该商品的详情或库存信息时调用。
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 规范编码
    normalized_product_id = normalized_resource_id(product_id)

    # 3. 构建请求参数
    tool_arguments = {"product_id": normalized_product_id}

    # 4. 调用工具执行器，返回结果
    return await tool_executor.execute_tool(runtime,
                                            "get_product",
                                            tool_arguments,
                                            lambda: ecommerce_client.get_json(f"/products/{normalized_product_id}")
                                            )


@tool
async def list_orders(runtime: ToolRuntime[AgentRunContext]) -> str:
    """
    查询当前用户的订单列表。
    用户询问自己的订单但没有明确订单编号时调用。
    返回订单编号、状态、金额、创建时间和商品信息，只读取数据，不取消订单、退款或修改地址。
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 调用工具执行器，返回结果
    # lambda: ecommerce_client.get_json("/orders")
    return await tool_executor.execute_tool(runtime,
                                            "list_orders",
                                            {},
                                            lambda: ecommerce_client.get_json("/orders"))


@tool
async def get_order(
        order_id: Annotated[str, "用户明确提供订单编号或订单列表返回的订单编号，例如 ORDER_001"],
        runtime: ToolRuntime[AgentRunContext]
) -> str:
    """
    查询当前用户的一条订单详情。
    用户已经明确订单编号，并询问该订单的状态、金额、创建时间或商品信息时调用。
    只读取数据，不取消订单、退款或修改地址。
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 规范编码
    normalized_order_id = normalized_resource_id(order_id)

    # 3. 构建请求参数
    tool_arguments = {"order_id": normalized_order_id}

    # 4. 调用工具执行器，返回结果
    return await tool_executor.execute_tool(runtime,
                                            "get_order",
                                            tool_arguments,
                                            lambda: ecommerce_client.get_json(f"/orders/{normalized_order_id}"))


@tool
async def get_logistics(
        order_id: Annotated[str, "用户明确提供订单编号或订单列表返回的订单编号，例如 ORDER_001"],
        runtime: ToolRuntime[AgentRunContext]
) -> str:
    """
    查询一个订单的物流公司、运单号、状态和物流轨迹。
    用户已经明确订单编号，并询问该订单的配送进度或物流信息时调用。
    订单基础信息应使用 get_order 查询
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 规范编码
    normalized_order_id = normalized_resource_id(order_id)

    # 3. 构建请求参数
    tool_arguments = {"order_id": normalized_order_id}

    # 4. 调用工具执行器，返回结果
    return await tool_executor.execute_tool(runtime,
                                            "get_logistics",
                                            tool_arguments,
                                            lambda: ecommerce_client.get_json(
                                                f"/orders/{normalized_order_id}/logistics"))


@tool
async def list_after_sales(
        runtime: ToolRuntime[AgentRunContext],
        order_id: Annotated[str | None, "可选的订单编号；提供后只查询该订单的售后记录"] = None
) -> str:
    """
    查询当前用户的售后申请记录。
    用户询问退款、退货或换货申请的处理进度时调用。
    已经明确订单编号时按订单查询，否则返回当前用户的全部售后记录。
    """

    # 1. 构建电商服务客户端
    ecommerce_client = EcommerceClient(access_token=runtime.context.access_token)

    # 2. 规范编码
    normalized_order_id = normalized_resource_id(order_id) if order_id is not None else None

    # 3. 构建请求参数
    tool_arguments = {"order_id": normalized_order_id} if normalized_order_id is not None else {}

    # 4. 调用工具执行器，返回结果
    # ecommerce_client.get_json("/after-sales", query_params=query_params)

    return await tool_executor.execute_tool(runtime,
                                            "list_after_sales",
                                            tool_arguments,
                                            lambda: ecommerce_client.get_json("/after-sales",
                                                                              query_params=tool_arguments))


@tool
async def load_skill(
        skill_code: Annotated[str, "用户当前问题最相关的领域码"],
        runtime: ToolRuntime[AgentRunContext],
) -> Command:
    """
    加载与用户问题对应的客服领域技能。
    用户问题属于某个领域，或用户问题切换到另一个领域时调用。
    加载后返回该领域技能的处理指引。
    """
    skill_definition = SKILL_CATALOG.get_skill_definition(skill_code)
    skill_guidance = "\n".join(
        f"{index}. {guidance}" for index, guidance in enumerate(skill_definition.guidance, start=1))
    return Command(
        update={
            "skill_code": skill_code,
            "messages": [ToolMessage(
                content=f"已经加载领域技能{skill_code}下的领域码，且该领域下的领域技能规则是{skill_guidance}",
                tool_call_id=runtime.tool_call_id)]
        }
    )



@tool
async def search_knowledge(
        query: Annotated[str, "需要查询的平台规则、服务政策或帮助说明"],
        runtime: ToolRuntime[AgentRunContext]
) -> str:
    """
    查询平台知识内容。
    用户询问售后规则、服务政策时调用。
    该工具不用于查询订单、商品、库存、物流进度等实时业务数据。
    """
    return await tool_executor.execute_tool(
        runtime=runtime,
        tool_name="search_knowledge",
        tool_arguments={"query": query},
        operate=lambda: search_kb()
    )
