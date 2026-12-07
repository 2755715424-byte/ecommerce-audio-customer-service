from datetime import UTC, datetime
from uuid import uuid4


def get_uid(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


def get_utcnow() -> datetime:
    return datetime.now(UTC)


def normalized_resource_id(resource_id: str) -> str:
    """
    职责：简单清洗商品ID 或者订单ID
    在数据库中商品ID:PRODUCT_OO1  订单ID: ORDER_001
    """

    return resource_id.strip().upper().replace("-", "_")
