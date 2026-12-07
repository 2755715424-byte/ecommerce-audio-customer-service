"""Worker 心跳状态。

两个轮询 Worker 跑在同一个事件循环里，这里用进程内字典记录心跳，
供 /health 判断协程是否还在领取任务。它只用于观测，不参与业务判断。
"""
import time
from typing import Any

# AI 调用最长 90 秒，心跳阈值给它留出余量；Realtime 正常 1 秒一轮。
_STALE_AFTER_SECONDS = {"ai": 120.0, "realtime": 30.0}

_WORKERS: dict[str, dict[str, Any]] = {
    "ai": {"last_heartbeat": 0.0, "last_error": None},
    "realtime": {"last_heartbeat": 0.0, "last_error": None},
}


def beat(name: str) -> None:
    """标记某个 Worker 刚刚完成一轮，或在长任务开始前报一次平安。"""
    _WORKERS[name]["last_heartbeat"] = time.time()


def record_error(name: str, exc: BaseException) -> None:
    """记录最近一次异常，便于 /health 直接看到根因，不必翻日志。"""
    _WORKERS[name]["last_error"] = f"{type(exc).__name__}: {exc}"


def snapshot() -> dict[str, dict[str, Any]]:
    """返回所有 Worker 的心跳快照。"""
    now = time.time()
    result: dict[str, dict[str, Any]] = {}
    for name, item in _WORKERS.items():
        last = float(item["last_heartbeat"] or 0)
        age = round(now - last, 1) if last else None
        limit = _STALE_AFTER_SECONDS.get(name, 60.0)
        result[name] = {
            "alive": age is not None and age <= limit,
            "heartbeat_age_seconds": age,
            "last_error": item["last_error"],
        }
    return result