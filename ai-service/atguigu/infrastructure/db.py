from typing import AsyncGenerator
from atguigu.app.models.models import Base
from logging import getLogger

from atguigu.common.event_loop import run_async

logger = getLogger(__name__)

from sqlalchemy.ext.asyncio import AsyncSession, AsyncEngine, create_async_engine, async_sessionmaker
from atguigu.common.settings import get_settings

async_engine: AsyncEngine = create_async_engine(
    url=get_settings().database_url,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=1800,
)

async_session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
    async_engine,
    expire_on_commit=False
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    async  with  async_session_factory() as session:
        try:
            yield session
        except Exception as e:
            logger.error(f"操作数据库出现异常 原因:{str(e)}")
            await session.rollback()
            raise e


async def init_database() -> None:
    async with async_engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)


if __name__ == "__main__":
    run_async(init_database())
