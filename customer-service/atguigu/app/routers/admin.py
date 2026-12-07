from typing import Any

from fastapi import APIRouter, status

from atguigu.app.dependecies import AdminServiceDep, StaffRoleDep, AdminRoleDep
from atguigu.app.schemas import ReplyRequest

router = APIRouter(prefix="/api/v1", tags=["管理端对应的路由"])


@router.get("/handoffs", description="查询有效状态的工单列表")
async def handoffs_endpoint(
        service: AdminServiceDep,
        _: StaffRoleDep  # 只做校验
):
    return await service.get_handoffs()


@router.get("/handoffs/{handoff_id}/messages", description="查询指定工单对应的会话下所有消息")
async def get_messages_endpoint(handoff_id: str,
                                service: AdminServiceDep,
                                _: StaffRoleDep  # 只做校验
                                ):
    """
    客服收到的前端通知的信号调用。
    客服没有收到前端通知，但是自己调用accept之后调用的。
    :param handoff_id:
    :param service:
    :param _:
    :return:
    """

    return await service.get_messages(handoff_id)


@router.post("/handoffs/{handoff_id}/accept", description="客服接收指定工单", status_code=status.HTTP_204_NO_CONTENT)
async def accept_handoff_endpoint(handoff_id: str,
                                  service: AdminServiceDep,
                                  staff_role: StaffRoleDep
                                  ):
    await service.accept_handoff(handoff_id, staff_role.user_id)


@router.post("/handoffs/{handoff_id}/messages", description="客服回复")
async def reply_message_endpoint(handoff_id: str,
                                 payload: ReplyRequest,
                                 service: AdminServiceDep,
                                 staff: StaffRoleDep
                                 ):
    await service.reply_message(handoff_id, payload, staff.user_id)


@router.post("/handoffs/{handoff_id}/resolve", description="客服关闭工单，结束服务")
async def resolve_handoff_endpoint(handoff_id: str,
                                   service: AdminServiceDep,
                                   staff: StaffRoleDep
                                   ):
    await service.resolve_handoff(handoff_id, staff.user_id)


@router.get("/admin/metrics")
async def get_metric_endpoint(
        service: AdminServiceDep,
        _: AdminRoleDep  # 只做校验

) -> dict[str, Any]:
    return await service.get_metric()
