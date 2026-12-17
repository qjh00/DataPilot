"""Windows 启停脚本的真实进程树与健康检查回归。

测试只使用动态空闲端口和临时目录中的假 HTTP 服务，不启动真实模型、
不读取开发数据库，也不按进程名批量结束 node/python。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(
    os.name != "nt" or shutil.which("powershell.exe") is None,
    reason="PowerShell 进程生命周期测试仅适用于 Windows",
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
START_PS1 = PROJECT_ROOT / "scripts" / "start.ps1"
STOP_PS1 = PROJECT_ROOT / "scripts" / "stop.ps1"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _is_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.2)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def _wait_until_closed(port: int, timeout: float = 12.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_listening(port):
            return True
        time.sleep(0.2)
    return not _is_listening(port)


def _run_powershell(script: Path, workspace: Path, backend: int, frontend: int, *args: str):
    command = [
        "powershell.exe",
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-File",
        str(script),
        "-WorkspaceRoot",
        str(workspace),
        "-BackendPort" if script == STOP_PS1 else "-Port",
        str(backend),
        "-FrontendPort",
        str(frontend),
        *args,
    ]
    workspace.mkdir(parents=True, exist_ok=True)
    output_path = workspace / f"qa-{script.stem}-{time.time_ns()}.log"
    with output_path.open("w", encoding="utf-8") as output:
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            stdout=output,
            stderr=subprocess.STDOUT,
            timeout=60,
            env=os.environ.copy(),
        )
    text = output_path.read_text(encoding="utf-8", errors="replace")
    return SimpleNamespace(returncode=completed.returncode, stdout=text, stderr="")


def _stop_roots_and_listeners(workspace: Path, ports: tuple[int, int]) -> None:
    """测试失败时的精确清理：只读该工作区 PID 文件和本次临时端口。"""
    pids: set[int] = set()
    pid_file = workspace / "runtime" / "dp-pids.json"
    if pid_file.exists():
        try:
            data = json.loads(pid_file.read_text(encoding="utf-8-sig"))
            for key in ("backend", "frontend"):
                if data.get(key):
                    pids.add(int(data[key]))
        except (OSError, ValueError, TypeError):
            pass

    id_list = ",".join(map(str, pids))
    port_list = ",".join(map(str, ports))
    script = """
$ProcessIds = @(__PROCESS_IDS__)
$Ports = @(__PORTS__)
$ids = @($ProcessIds)
foreach ($port in $Ports) {
    $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    foreach ($conn in $conns) { $ids += [int]$conn.OwningProcess }
}
foreach ($id in ($ids | Select-Object -Unique)) {
    if (Get-Process -Id $id -ErrorAction SilentlyContinue) {
        Stop-Process -Id $id -Force -ErrorAction SilentlyContinue
    }
}
""".replace("__PROCESS_IDS__", id_list).replace("__PORTS__", port_list)
    subprocess.run(
        [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        timeout=30,
    )


@pytest.fixture
def fake_services(tmp_path: Path):
    module_dir = tmp_path / "fake-module"
    uvicorn_dir = module_dir / "uvicorn"
    uvicorn_dir.mkdir(parents=True)
    (uvicorn_dir / "__init__.py").write_text("", encoding="utf-8")
    (uvicorn_dir / "__main__.py").write_text(
        """
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = int(os.environ["QA_BACKEND_PORT"])
delay = float(os.environ.get("QA_HEALTH_DELAY_SECONDS", "0"))
unhealthy = os.environ.get("QA_HEALTH_UNHEALTHY") == "1"
started = time.monotonic()

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/healthz" and not unhealthy and time.monotonic() - started >= delay:
            body = b'{"status":"ok"}'
            self.send_response(200)
        else:
            body = b'{"status":"starting"}'
            self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *args):
        pass

ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
""",
        encoding="utf-8",
    )

    frontend_script = tmp_path / "fake_frontend.py"
    frontend_script.write_text(
        """
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

port = int(os.environ["DATAPILOT_VITE_PORT"])
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"fake frontend")
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
""",
        encoding="utf-8",
    )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm_cmd = bin_dir / "npm.cmd"
    npm_cmd.write_text(
        f'@echo off\r\n"{sys.executable}" "{frontend_script}"\r\n',
        encoding="ascii",
    )

    old_path = os.environ.get("PATH", "")
    old_pythonpath = os.environ.get("PYTHONPATH", "")
    os.environ["PATH"] = f"{bin_dir}{os.pathsep}{old_path}"
    os.environ["PYTHONPATH"] = f"{module_dir}{os.pathsep}{old_pythonpath}"
    yield tmp_path
    os.environ["PATH"] = old_path
    os.environ["PYTHONPATH"] = old_pythonpath


def test_start_waits_for_slow_health_and_failure_returns_nonzero(
    tmp_path: Path, fake_services
) -> None:
    backend = _free_port()
    frontend = _free_port()
    workspace = tmp_path / "workspace"
    os.environ["QA_BACKEND_PORT"] = str(backend)
    os.environ["QA_HEALTH_DELAY_SECONDS"] = "2.5"
    os.environ.pop("QA_HEALTH_UNHEALTHY", None)
    try:
        result = _run_powershell(
            START_PS1, workspace, backend, frontend, "-WaitSeconds", "10"
        )
        combined = result.stdout + result.stderr
        assert result.returncode == 0, combined
        assert "Backend healthy" in combined
        assert "DataPilot started" in combined
        assert _is_listening(backend)
        assert _is_listening(frontend)
    finally:
        _stop_roots_and_listeners(workspace, (backend, frontend))
        os.environ.pop("QA_BACKEND_PORT", None)
        os.environ.pop("QA_HEALTH_DELAY_SECONDS", None)


def test_start_health_timeout_fails_and_cleans_up(
    tmp_path: Path, fake_services
) -> None:
    backend = _free_port()
    frontend = _free_port()
    workspace = tmp_path / "workspace"
    os.environ["QA_BACKEND_PORT"] = str(backend)
    os.environ["QA_HEALTH_UNHEALTHY"] = "1"
    try:
        result = _run_powershell(
            START_PS1, workspace, backend, frontend, "-WaitSeconds", "1"
        )
        combined = result.stdout + result.stderr
        assert result.returncode != 0, combined
        assert "DataPilot started" not in combined
        assert not _is_listening(backend)
        assert not _is_listening(frontend)
    finally:
        _stop_roots_and_listeners(workspace, (backend, frontend))
        os.environ.pop("QA_BACKEND_PORT", None)
        os.environ.pop("QA_HEALTH_UNHEALTHY", None)


def test_stop_without_pid_file_does_not_kill_unmanaged_listener(
    tmp_path: Path, fake_services
) -> None:
    backend = _free_port()
    frontend = _free_port()
    workspace = tmp_path / "no-pid-workspace"
    os.environ["QA_BACKEND_PORT"] = str(backend)
    os.environ["QA_HEALTH_DELAY_SECONDS"] = "0"
    os.environ.pop("QA_HEALTH_UNHEALTHY", None)
    try:
        # 直接启动一个不属于该工作区 PID 文件的监听器。
        env = os.environ.copy()
        env["PYTHONPATH"] = str(tmp_path / "fake-module") + os.pathsep + env.get("PYTHONPATH", "")
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn"],
            cwd=PROJECT_ROOT,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not _is_listening(backend):
            time.sleep(0.2)
        assert _is_listening(backend)

        stopped = _run_powershell(STOP_PS1, workspace, backend, frontend)
        combined = stopped.stdout + stopped.stderr
        assert stopped.returncode != 0, combined
        assert _is_listening(backend), "无 PID 文件时默认端口扫描误杀了无关监听者"

        explicit = _run_powershell(
            STOP_PS1,
            workspace,
            backend,
            frontend,
            "-AllowUnmanagedPortStop",
        )
        assert explicit.returncode == 0, explicit.stdout + explicit.stderr
        assert _wait_until_closed(backend)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        _stop_roots_and_listeners(workspace, (backend, frontend))
        os.environ.pop("QA_BACKEND_PORT", None)
        os.environ.pop("QA_HEALTH_DELAY_SECONDS", None)


def test_stop_kills_npm_child_tree_and_allows_same_port_restart(
    tmp_path: Path, fake_services
) -> None:
    backend = _free_port()
    frontend = _free_port()
    workspace = tmp_path / "workspace"
    os.environ["QA_BACKEND_PORT"] = str(backend)
    os.environ["QA_HEALTH_DELAY_SECONDS"] = "0"
    os.environ.pop("QA_HEALTH_UNHEALTHY", None)
    try:
        first = _run_powershell(
            START_PS1, workspace, backend, frontend, "-WaitSeconds", "10"
        )
        assert first.returncode == 0, first.stdout + first.stderr
        assert _is_listening(frontend)

        stopped = _run_powershell(STOP_PS1, workspace, backend, frontend)
        assert stopped.returncode == 0, stopped.stdout + stopped.stderr
        assert _wait_until_closed(backend), "后端停止后仍监听"
        assert _wait_until_closed(frontend), "npm 子进程残留，前端端口未关闭"

        second = _run_powershell(
            START_PS1, workspace, backend, frontend, "-WaitSeconds", "10"
        )
        assert second.returncode == 0, second.stdout + second.stderr
        assert "Frontend port" not in second.stdout
        assert _is_listening(backend)
        assert _is_listening(frontend)

        stopped_again = _run_powershell(STOP_PS1, workspace, backend, frontend)
        assert stopped_again.returncode == 0, stopped_again.stdout + stopped_again.stderr
        assert _wait_until_closed(backend)
        assert _wait_until_closed(frontend)
    finally:
        _stop_roots_and_listeners(workspace, (backend, frontend))
        os.environ.pop("QA_BACKEND_PORT", None)
        os.environ.pop("QA_HEALTH_DELAY_SECONDS", None)
