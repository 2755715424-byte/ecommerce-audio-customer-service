"""
负责处理消息
"""
import asyncio
import logging
import httpx
from typing import Any

from atguigu.app.models.models import ConversationTurn
from atguigu.app.services.auth import encode_access_token
from atguigu.app.services.chat import ChatService
from atguigu.app.worker.status import beat, record_error
from atguigu.common.settings import get_settings
from atguigu.infrastructure.db import AsyncSessionFactory

logging.basicConfig(level=logging.INFO)

logger = logging.getLogger(__name__)


class AIWorker:

    def __init__(self):

        self._settings = get_settings()
        self._session_factory = AsyncSessionFactory

    async def start(self):
        """
        职责：主轮询方法的入口
        :return:
        """
        logger.info("AI Worker已启动")

        while True:
            try:
                # 先报一次平安，再进入可能耗时 90 秒的 AI 调用。
                beat("ai")
                claimed_turn = await self._claim_process_turn()
                # 没有领取到，休眠一会，为了防止cpu空转
                if not claimed_turn:
                    await asyncio.sleep(self._settings.ai_worker_poll_interval_ms / 1000)  # 100ms
            except asyncio.CancelledError:
                # 服务关闭时 lifespan 会取消这个任务，必须让取消信号继续向上传播。
                raise
            except Exception as exc:
                # 单个轮次的异常不能让整个 Worker 静默退出：记录后停 5 秒继续。
                record_error("ai", exc)
                logger.exception("AI Worker 轮询异常，5 秒后继续")
                await asyncio.sleep(5)

    async def _claim_process_turn(self) -> bool:
        """
        职责：领取轮次并且处理领到的轮次
        :return:
        """

        async  with  self._session_factory() as session:
            # 1. 实例化ChatService
            chat_service = ChatService(session)

            # 2. 领取轮次并且组装AI Service请求的载荷数据
            claimed_turn_payload = await chat_service.claim_turn_build_payload()
            if claimed_turn_payload is None:
                return False

            # 3. 解包claimed_turn_payload--->tuple[claimed_turn,payload]
            claimed_turn, payload, user_id = claimed_turn_payload

            # 4. 调用AI Service
            ai_result, error = await self._call_ai_service(payload, user_id)

            # 5. 处理AI Service结果、以及修改轮次的终态
            await chat_service.finish_turn(claimed_turn, ai_result, error)

            return True

    async def _call_ai_service(self,
                               payload: dict[str, Any],
                               user_id: str
                               ) -> tuple[dict[str, Any] | None, Exception | None]:
        """
        职责：调用AI Service
        携带两部分的认证信息：
        1. 用户身份的令牌，确保AI Service推理任务的时候，锁定用户
        2. 服务之间调用认证令牌。确保服务调用可信
        :param payload:
        :param user_id:
        :return:
        """

        # 1. 构建访问令牌
        access_token = encode_access_token(user_id)

        # 2. 构建请求头数据
        headers = {
            "Authorization": f"Bearer {access_token}",
            "X-Internal-Service-Token": self._settings.internal_service_token,
        }

        # 3. 获取http客户端，发送请求 获取响应(粘贴)

        # c) 构建超时
        timeout = httpx.Timeout(self._settings.ai_timeout_seconds, connect=3)

        # d) 发送请求
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
                response = await client.post(
                    f"{self._settings.ai_service_url}/internal/v1/agent/runs",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                return response.json(), None
        except Exception as exc:
            logger.exception("会话 %s 调用 AI Service 失败: %s", payload["conversation_id"], exc)
            return None, exc
