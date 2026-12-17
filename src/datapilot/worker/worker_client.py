"""DP-007 工作进程客户端：在独立子进程执行查询，强制超时终止进程树。

职责：
- 启动子进程 ``python -m datapilot.worker.query_worker``，stdin 传请求 JSON，
  stdout 收 ResultView JSON；
- 超时通过 Windows Job Object 的 ``KILL_ON_JOB_CLOSE``：关闭 Job 句柄即杀光
  进程树，保证「超时无部分成功」；
- 子进程环境剥离模型 API Key，杜绝密钥泄露到执行进程；
- 任何失败（超时/崩溃/输出无法解析）抛 ``WorkerError``，不返回部分结果。

设计取舍（决策点 1 选 A）：用 ctypes 直接调 Win32 Job Object，零新增依赖，
不引入 psutil 等第三方库。非 Windows 平台回退为直接 kill 子进程
（本项目目标平台为 Windows，回退路径不保证进程树终止）。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from datapilot.domain.query.query_plan import QueryPlan
from datapilot.domain.results.result_view import ResultView

# 子进程不得继承的密钥：模型供应商 API Key
_API_KEY_NAMES = ("DASHSCOPE_API_KEY", "DEEPSEEK_API_KEY")


class WorkerError(Exception):
    """工作进程执行失败：超时 / 崩溃 / 输出无法解析。不返回部分结果。"""

    def __init__(self, message: str, *, kind: str = "worker") -> None:
        super().__init__(message)
        self.kind = kind  # timeout / crash / parse / worker


def sanitize_environ(environ: dict) -> dict:
    """返回剥离模型密钥后的环境变量副本，其余变量原样保留。"""
    clean = dict(environ)
    for name in _API_KEY_NAMES:
        clean.pop(name, None)
    return clean


def _plan_to_dict(plan: QueryPlan) -> dict:
    return {
        "dataset_id": plan.dataset_id,
        "internal_table_name": plan.internal_table_name,
        "data_sql": plan.data_sql,
        "data_params": list(plan.data_params),
        "count_sql": plan.count_sql,
        "count_params": list(plan.count_params),
        "output_columns": [
            {
                "name": c.name,
                "source_field_id": c.source_field_id,
                "aggregation": c.aggregation,
                "data_type": c.data_type,
                "semantic": c.semantic,
                "time_grain": c.time_grain,
            }
            for c in plan.output_columns
        ],
        # DP-057：联合查询参与表（工作进程授权器白名单）
        "join_tables": list(plan.join_tables),
    }


# ---------------------------------------------------------------------------
# Windows Job Object（ctypes 零依赖）
# ---------------------------------------------------------------------------

_IS_WINDOWS = os.name == "nt"

if _IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _JobObjectExtendedLimitInformation = 9
    _PROCESS_ALL_ACCESS = 0x1F0FFF
    _CREATE_BREAKAWAY_FROM_JOB = 0x01000000

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.POINTER(ctypes.c_ulong)),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ]

    def create_job_object() -> int:
        """创建配置了 KILL_ON_JOB_CLOSE 的 Job Object，返回句柄。"""
        handle = _kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = _kernel32.SetInformationJobObject(
            handle,
            _JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            raise ctypes.WinError(ctypes.get_last_error())
        return handle

    def assign_process_to_job(job: int, pid: int) -> None:
        """把指定 pid 的进程加入 Job。"""
        handle = _kernel32.OpenProcess(_PROCESS_ALL_ACCESS, False, pid)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not _kernel32.AssignProcessToJobObject(job, handle):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            _kernel32.CloseHandle(handle)

    def close_handle(handle: int) -> None:
        """关闭句柄。若为 Job 句柄且配置了 KILL_ON_JOB_CLOSE，会杀光进程树。"""
        if handle:
            _kernel32.CloseHandle(handle)

else:  # 非 Windows：占位实现，进程树终止回退为直接 kill 子进程
    _CREATE_BREAKAWAY_FROM_JOB = 0

    def create_job_object() -> int:
        return 0

    def assign_process_to_job(job: int, pid: int) -> None:
        return None

    def close_handle(handle: int) -> None:
        return None


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


def run_query(
    db_path: Path,
    plan: QueryPlan,
    *,
    timeout_seconds: int,
    max_result_rows: int,
    user_limit: int | None = None,
) -> ResultView:
    """在独立只读工作进程执行已校验查询，返回 ResultView。

    Args:
        db_path: 分析库文件路径。
        plan: 已通过 QueryPolicy 的查询计划。
        timeout_seconds: 超时秒数（含子进程启动），到期杀进程树。
        max_result_rows: 结果保留行数上限（>0，生产由 config 传入 500）。
        user_limit: 用户主动指定的返回行数（Top N），None 时用 max_result_rows。

    Raises:
        WorkerError: 超时 / 子进程崩溃 / 输出无法解析。不返回部分结果。
        ValueError: 参数非法。
    """
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds 必须大于 0")
    if max_result_rows <= 0:
        raise ValueError("max_result_rows 必须大于 0")
    if user_limit is not None and user_limit <= 0:
        raise ValueError("user_limit 必须大于 0")

    request = json.dumps(
        {
            "db_path": str(db_path),
            "plan": _plan_to_dict(plan),
            "timeout_seconds": timeout_seconds,
            "max_result_rows": max_result_rows,
            "user_limit": user_limit,
        },
        ensure_ascii=False,
    ).encode("utf-8")

    env = sanitize_environ(os.environ)
    # 强制子进程 stdout/stderr 使用 UTF-8，防止 Windows 中文系统默认 GBK 导致解码失败
    env["PYTHONIOENCODING"] = "utf-8"

    job = create_job_object() if _IS_WINDOWS else 0
    job_closed = False
    job_assigned = False
    child: subprocess.Popen | None = None
    try:
        child = subprocess.Popen(
            [sys.executable, "-m", "datapilot.worker.query_worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            creationflags=_CREATE_BREAKAWAY_FROM_JOB if _IS_WINDOWS else 0,
        )

        if _IS_WINDOWS and job:
            try:
                assign_process_to_job(job, child.pid)
                job_assigned = True
            except OSError:
                # 嵌套 Job 且父 Job 不允许 breakaway：退化为不绑定 Job，
                # 超时时用 child.kill() 兜底（本 worker 不派生孙进程，足够）
                job_assigned = False

        try:
            stdout, stderr = child.communicate(request, timeout=timeout_seconds)
        except subprocess.TimeoutExpired:
            # 杀进程树：优先关 Job 句柄（KILL_ON_JOB_CLOSE）
            if _IS_WINDOWS and job and job_assigned and not job_closed:
                close_handle(job)
                job_closed = True
            _reap(child, fallback_kill=True)
            raise WorkerError(
                f"查询超时（>{timeout_seconds}s），进程树已终止",
                kind="timeout",
            )

        if child.returncode != 0:
            snippet = stderr.decode("utf-8", errors="replace")[-800:]
            raise WorkerError(
                f"工作进程异常退出（code={child.returncode}）：{snippet}",
                kind="crash",
            )

        try:
            data = json.loads(stdout.decode("utf-8"))
            return ResultView.from_dict(data)
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise WorkerError(
                f"工作进程输出无法解析：{exc}", kind="parse"
            ) from exc
    finally:
        if child is not None:
            for pipe in (child.stdin, child.stdout, child.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        if _IS_WINDOWS and job and not job_closed:
            close_handle(job)
            job_closed = True


def _reap(child: subprocess.Popen, *, fallback_kill: bool) -> None:
    """等待子进程退出；必要时兜底 kill。"""
    try:
        child.wait(timeout=8)
        return
    except subprocess.TimeoutExpired:
        pass
    if fallback_kill:
        try:
            child.kill()
        except Exception:
            pass
        try:
            child.wait(timeout=5)
        except Exception:
            pass
