"""DP-126：HTTP 响应后的分析任务执行器。

仅限制进程内并发，不引入消息队列。任务仍在响应发送后运行；调用方等待
future 是为了让 ASGI 测试客户端和优雅停机感知任务结束，并不阻塞已发送的
HTTP 响应。身份与归属校验已在 API 依赖和同步准备阶段完成。
"""

from __future__ import annotations

import logging
from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from typing import Callable

logger = logging.getLogger(__name__)


class AnalysisTaskDispatcher:
    def __init__(self, max_concurrent: int = 2) -> None:
        if max_concurrent not in (1, 2):
            raise ValueError("分析任务并发数仅允许 1 或 2")
        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrent,
            thread_name_prefix="datapilot-analysis",
        )
        self._lock = Lock()
        self._futures: set[Future[None]] = set()

    def run_and_wait(self, func: Callable[[str], None], run_id: str) -> None:
        future = self._submit(func, run_id)
        future.result()

    def _submit(self, func: Callable[[str], None], run_id: str) -> Future[None]:
        def wrapped() -> None:
            try:
                func(run_id)
            except Exception as exc:  # noqa: BLE001 - 编排器已兜底，这里防止线程静默
                logger.exception(
                    "analysis_task_unexpected_failure",
                    extra={"run_id": run_id, "error_type": type(exc).__name__},
                )

        future = self._executor.submit(wrapped)
        with self._lock:
            self._futures.add(future)
        future.add_done_callback(self._discard)
        return future

    def _discard(self, future: Future[None]) -> None:
        with self._lock:
            self._futures.discard(future)

    def shutdown(self) -> None:
        """停止接收新任务并等待已排队/运行任务，避免退出时留下半截写入。

        单次模型与查询均有既有超时；这里不强制杀死线程，也不削弱 QueryWorker
        的进程隔离。API 停止接收新请求后才由 lifespan 调用。
        """
        self._executor.shutdown(wait=True, cancel_futures=False)
