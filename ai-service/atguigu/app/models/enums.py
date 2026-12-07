from enum import StrEnum


class AgentTraceStatus(StrEnum):
    """
    Agent运行的状态

    """

    RUNNING = "RUNNING"  # Agent正在运行
    COMPLETED = "COMPLETED"  # Agent运行完毕(成功运行完)
    FAILED = "FAILED"  # Agent运行期间出现问题


class ReplyType(StrEnum):
    ANSWER = "ANSWER"     # 完全是一次正常基于工具调用后的结果，正常的寒暄
    CLARIFY="CLARIFY"         #  我想取消订单、我想查询订单 需要用户选择的时候
    DECLINE="DECLINE"         #  我想查询今天的天气（业务范围的能力），业务工具都失败了
    REQUEST_HANDOFF="REQUEST_HANDOFF"   # 我想转接人工（明确）  or  “存在很明显争议”

