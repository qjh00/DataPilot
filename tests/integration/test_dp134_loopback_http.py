"""DP-134 可选真实回环网络冒烟：标准库 HTTP + 临时 uvicorn，零新增依赖。

默认 skip；显式设置 DP134_RUN_LOOPBACK=1 和正确的 DP134_REAL_CSV_PATH 后运行。
只绑定 127.0.0.1 随机端口，使用临时工作区；不连接已有服务、不扫描端口。
模型输出为 scripted，不代表真实模型 AI Eval。
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import socket
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import uvicorn

from datapilot.config import Settings
from datapilot.app import create_app
from datapilot.infrastructure.db.connection import connect_metadata
from datapilot.infrastructure.db.migrations import apply_migrations
from datapilot.middleware import SESSION_COOKIE_NAME
from datapilot.services.session_service import SessionService
from tests.integration.test_dp134_http_multiturn import (
    CSV_SHA256,
    ScriptedGateway,
    _analysis,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("DP134_RUN_LOOPBACK") != "1",
    reason="设置 DP134_RUN_LOOPBACK=1 后执行真实 127.0.0.1 TCP 回环冒烟",
)


class HttpClient:
    def __init__(self, base_url: str, cookie: str):
        parts = urlsplit(base_url)
        self.host = parts.hostname
        self.port = parts.port
        self.cookie = cookie
        self.evidence = []

    def request(self, method: str, path: str, *, body: bytes | None = None,
                headers: dict[str, str] | None = None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=30)
        all_headers = {
            "Cookie": self.cookie,
            "Accept": "application/json",
            "Connection": "close",
        }
        if body is not None:
            all_headers["Content-Length"] = str(len(body))
        all_headers.update(headers or {})
        try:
            conn.request(method, path, body=body, headers=all_headers)
            response = conn.getresponse()
            payload = response.read()
            status = response.status
        finally:
            conn.close()
        self.evidence.append({"method": method, "path": path, "status": status})
        return status, payload

    def json(self, method: str, path: str, value=None):
        body = None if value is None else json.dumps(value, ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json; charset=utf-8"} if body else {}
        status, payload = self.request(method, path, body=body, headers=headers)
        decoded = json.loads(payload.decode("utf-8")) if payload else {}
        assert 200 <= status < 300, (method, path, status, decoded)
        return status, decoded


def _session_token(metadata_db: Path) -> str:
    conn = connect_metadata(metadata_db)
    try:
        apply_migrations(conn)
        user_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.execute(
            "INSERT INTO users (id, username, password_hash, salt, role, status,"
            " must_change_password, failed_login_count, locked_until,"
            " created_at, updated_at)"
            " VALUES (?, ?, 'loopback-test-hash', 'loopback-test-salt', 'admin',"
            " 'active', 0, 0, NULL, ?, ?)",
            (user_id, f"loopback-{user_id[:8]}", now, now),
        )
        conn.commit()
    finally:
        conn.close()
    token, _ = SessionService(metadata_db).issue(user_id, datetime.now(timezone.utc))
    return f"{SESSION_COOKIE_NAME}={token}"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_health(client: HttpClient, server: uvicorn.Server, thread: threading.Thread):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        if not thread.is_alive():
            raise AssertionError("uvicorn 回环服务线程提前退出")
        try:
            status, payload = client.request("GET", "/healthz")
            if status == 200 and json.loads(payload)["status"] == "ok":
                return
        except (OSError, ValueError):
            time.sleep(0.15)
    raise AssertionError("等待回环 /healthz 超时")


def _upload_body(csv_bytes: bytes):
    boundary = f"----dp134-{uuid.uuid4().hex}"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="dp134_loopback.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode("utf-8") + csv_bytes + f"\r\n--{boundary}--\r\n".encode("ascii")
    return body, f"multipart/form-data; boundary={boundary}"


def test_real_tcp_loopback_t002(tmp_path: Path):
    raw_path = os.environ.get("DP134_REAL_CSV_PATH")
    if not raw_path:
        pytest.skip("设置 DP134_REAL_CSV_PATH 后执行真实 CSV 回环冒烟")
    source = Path(raw_path)
    if hashlib.sha256(source.read_bytes()).hexdigest() != CSV_SHA256:
        raise AssertionError("DP134_REAL_CSV_PATH 的 SHA-256 不匹配")

    settings = Settings(workspace_root=tmp_path)
    metadata_db = tmp_path / "data" / "metadata.db"
    metadata_db.parent.mkdir(parents=True, exist_ok=True)
    cookie = _session_token(metadata_db)

    app = create_app(settings)
    port = _free_port()
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning", access_log=False
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name="dp134-loopback-uvicorn", daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    client = HttpClient(base_url, cookie)
    run_ids = []
    try:
        _wait_health(client, server, thread)
        # lifespan 会按真实配置构造网关；必须等启动完成后再替换为零 Token 脚本。
        app.state.model_gateway = ScriptedGateway([
            lambda cat: _analysis(cat, days=None, by_channel=True),
            lambda cat: _analysis(cat, days=7, by_channel=True),
        ])
        body, content_type = _upload_body(source.read_bytes())
        status, payload = client.request(
            "POST", "/api/v1/uploads", body=body, headers={"Content-Type": content_type}
        )
        assert status in {200, 201}, (status, payload[:500])
        upload_id = json.loads(payload)["upload_id"]
        _, confirmed = client.json(
            "POST", f"/api/v1/uploads/{upload_id}/confirm", {"name": "DP134 回环固定数据"}
        )
        dataset_id = confirmed["dataset_id"]
        _, session = client.json("POST", "/api/v1/sessions", {"dataset_id": dataset_id})
        session_id = session["session_id"]

        for sequence in (1, 2):
            _, submitted = client.json(
                "POST", f"/api/v1/sessions/{session_id}/turns",
                {"question": "DP134 真实 TCP 固定意图", "client_turn_id": f"loop-{sequence}"},
            )
            run_id = submitted["run_id"]
            run_ids.append(run_id)
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                _, run = client.json("GET", f"/api/v1/runs/{run_id}")
                if run["state"] in {"SUCCEEDED", "FAILED", "EMPTY", "REFUSED"}:
                    break
                time.sleep(0.2)
            else:
                raise AssertionError(f"run {run_id} 轮询超时")
            assert run["state"] == "SUCCEEDED", run.get("error")

        _, result = client.json("GET", f"/api/v1/runs/{run_ids[-1]}/result")
        actual = {row[0]: round(float(row[1]), 2) for row in result["rows"]}
        assert actual == {
            "京东": 9283.92,
            "天猫": 16094.52,
            "抖音商城": 5767.91,
            "拼多多": 7184.36,
            "淘宝": 16699.87,
            "自营商城": 3048.19,
        }
        _, history = client.json("GET", f"/api/v1/sessions/{session_id}/turns")
        assert [item["run"]["run_id"] for item in history["items"]] == list(reversed(run_ids))

        print("DP134_LOOPBACK_EVIDENCE " + json.dumps({
            "transport": "real TCP loopback HTTP",
            "host": "127.0.0.1",
            "port": port,
            "model_gateway": "scripted",
            "run_ids": run_ids,
            "states": ["SUCCEEDED", "SUCCEEDED"],
            "answer_rows": result["row_count"],
            "answer_total_row_count": result["answer_total_row_count"],
            "history_sequences": [item["sequence"] for item in history["items"]],
            "request_count": len(client.evidence),
        }, ensure_ascii=False), flush=True)
    finally:
        server.should_exit = True
        thread.join(timeout=20)
        assert not thread.is_alive(), "回环 uvicorn 未能在 20 秒内停止"
