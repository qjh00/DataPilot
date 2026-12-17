"""DP-129 / AC32-101~103：精确 Origin 配置与写请求来源校验。

这些测试只构造 ASGI scope，不读取 X-Forwarded-*；TestClient 仅用于验证
create_app 的配置注入和代表性真实路由。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from datapilot.app import create_app
from datapilot.config import Settings, load_settings
from datapilot.middleware import CsrfGuardMiddleware
from tests.conftest import make_test_client

DEFAULT_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"
LAN_ORIGIN = "http://192.168.1.183:5180"


def _settings(tmp_path: Path, trusted_origins: str = DEFAULT_ORIGINS) -> Settings:
    return Settings(
        workspace_root=tmp_path,
        trusted_origins=trusted_origins,
        _env_file=None,
    )


def _scope(
    *,
    method: str = "POST",
    path: str = "/api/v1/auth/login",
    scheme: str = "http",
    host: str = "127.0.0.1:8000",
    origin: str | None = None,
    fetch_site: str | None = None,
    forwarded_host: str | None = None,
    forwarded_proto: str | None = None,
) -> dict:
    headers = [(b"host", host.encode("ascii"))]
    if origin is not None:
        headers.append((b"origin", origin.encode("ascii")))
    if fetch_site is not None:
        headers.append((b"sec-fetch-site", fetch_site.encode("ascii")))
    if forwarded_host is not None:
        headers.append((b"x-forwarded-host", forwarded_host.encode("ascii")))
    if forwarded_proto is not None:
        headers.append((b"x-forwarded-proto", forwarded_proto.encode("ascii")))
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": scheme,
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("192.0.2.10", 51000),
        "server": ("127.0.0.1", 8000),
    }


async def _dispatch(scope: dict, trusted_origins) -> int:
    statuses: list[int] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    async def downstream(scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = CsrfGuardMiddleware(downstream, trusted_origins=trusted_origins)
    await app(scope, receive, send)
    assert len(statuses) == 1
    return statuses[0]


def _post_status(
    tmp_path: Path,
    *,
    origin: str | None,
    host: str = "127.0.0.1:8000",
    scheme: str = "http",
    fetch_site: str | None = None,
    trusted_origins: str = DEFAULT_ORIGINS,
    forwarded_host: str | None = None,
    forwarded_proto: str | None = None,
    method: str = "POST",
    path: str = "/api/v1/auth/login",
) -> int:
    settings = _settings(tmp_path, trusted_origins)
    scope = _scope(
        method=method,
        path=path,
        scheme=scheme,
        host=host,
        origin=origin,
        fetch_site=fetch_site,
        forwarded_host=forwarded_host,
        forwarded_proto=forwarded_proto,
    )
    return asyncio.run(_dispatch(scope, settings.trusted_origin_keys))


# ---- AC32-101：scheme/host/port 精确矩阵 ----------------------------------


@pytest.mark.parametrize(
    ("scheme", "host", "origin"),
    [
        ("http", "127.0.0.1:8000", "http://127.0.0.1:8000"),
        ("https", "example.com:443", "https://example.com"),
        ("http", "example.com", "http://example.com:80"),
        ("http", "localhost:5173", "http://localhost:5173/"),
    ],
)
def test_same_direct_target_origin_allowed(
    tmp_path: Path, scheme: str, host: str, origin: str
) -> None:
    assert _post_status(tmp_path, origin=origin, scheme=scheme, host=host) == 204


@pytest.mark.parametrize(
    ("origin", "scheme", "host"),
    [
        ("http://127.0.0.1:5181", "http", "127.0.0.1:8000"),
        ("http://example.com:8000", "http", "example.com:9000"),
        ("https://example.com:8000", "http", "example.com:8000"),
        ("http://example.com:8000", "https", "example.com:8000"),
        ("http://localhost:8000", "http", "127.0.0.1:8000"),
        ("http://127.0.0.1:8000", "http", "localhost:8000"),
    ],
)
def test_direct_target_mismatch_rejected(
    tmp_path: Path, origin: str, scheme: str, host: str
) -> None:
    assert _post_status(tmp_path, origin=origin, scheme=scheme, host=host) == 403


def test_trusted_lan_origin_allowed_but_wrong_lan_port_rejected(
    tmp_path: Path,
) -> None:
    assert (
        _post_status(
            tmp_path,
            origin=LAN_ORIGIN,
            host="127.0.0.1:8010",
            trusted_origins=LAN_ORIGIN,
        )
        == 204
    )
    assert (
        _post_status(
            tmp_path,
            origin="http://192.168.1.183:5181",
            host="127.0.0.1:8010",
            trusted_origins=LAN_ORIGIN,
        )
        == 403
    )


def test_forwarded_headers_do_not_change_direct_target(tmp_path: Path) -> None:
    status = _post_status(
        tmp_path,
        origin="https://lan.example:5180",
        scheme="http",
        host="127.0.0.1:8010",
        forwarded_host="lan.example:5180",
        forwarded_proto="https",
    )
    assert status == 403


@pytest.mark.parametrize(
    "origin",
    [
        "null",
        "*",
        "not-a-url",
        "ftp://example.com",
        "http://",
        "http://example.com/path",
        "http://example.com?x=1",
        "http://example.com#fragment",
        "http://user:pass@example.com",
        "http://example.com:bad",
        "http://exa mple.com",
    ],
)
def test_malformed_or_disallowed_request_origin_rejected(
    tmp_path: Path, origin: str
) -> None:
    assert _post_status(tmp_path, origin=origin) == 403


# ---- 无 Origin / Sec-Fetch-Site / 非写方法：保留原规则 --------------------


def test_no_origin_non_browser_client_allowed(tmp_path: Path) -> None:
    assert _post_status(tmp_path, origin=None) == 204


def test_cross_site_fetch_metadata_still_rejected_even_for_trusted_origin(
    tmp_path: Path,
) -> None:
    assert (
        _post_status(
            tmp_path,
            origin=LAN_ORIGIN,
            fetch_site="cross-site",
            host="127.0.0.1:8010",
            trusted_origins=LAN_ORIGIN,
        )
        == 403
    )


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_safe_methods_not_blocked_by_origin_guard(
    tmp_path: Path, method: str
) -> None:
    assert (
        _post_status(
            tmp_path,
            method=method,
            origin="http://evil.example",
            path="/api/v1/datasets",
        )
        == 204
    )


def test_non_api_write_not_handled_by_this_guard(tmp_path: Path) -> None:
    assert (
        _post_status(
            tmp_path,
            origin="http://evil.example",
            path="/not-api",
        )
        == 204
    )


# ---- AC32-102：配置规范化与 fail-fast -------------------------------------


def test_defaults_are_exact_localhost_and_127_5173(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    assert settings.trusted_origin_keys == frozenset(
        {
            ("http", "localhost", 5173),
            ("http", "127.0.0.1", 5173),
        }
    )


def test_trusted_origin_normalizes_whitespace_trailing_slash_scheme_and_host(
    tmp_path: Path,
) -> None:
    settings = _settings(
        tmp_path,
        f"  HTTP://LOCALHOST:5173/ , {LAN_ORIGIN}/  ",
    )
    assert settings.trusted_origin_keys == frozenset(
        {
            ("http", "localhost", 5173),
            ("http", "192.168.1.183", 5180),
        }
    )


@pytest.mark.parametrize(
    "value",
    [
        "*",
        "https://*.example.com",
        "http://example.com/path",
        "http://example.com/path/",
        "http://example.com//",
        "http://example.com?x=1",
        "http://example.com#frag",
        "http://user@example.com",
        "http://user:pass@example.com",
        "ftp://example.com",
        "example.com",
        "http://",
        "http:///path",
        "http://example.com:99999",
        "http://example.com:0",
        "http://example.com:",
        "http://127.0.0.999:5173",
        "http://example.com.",
        "http://example.com:bad",
        "http://exa mple.com",
        "http://example.com,,http://localhost:5173",
        ",",
    ],
)
def test_invalid_trusted_origin_config_rejected(
    tmp_path: Path, value: str
) -> None:
    with pytest.raises(ValidationError):
        _settings(tmp_path, value)


def test_load_settings_invalid_item_reports_index_and_format(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv(
        "DATAPILOT_TRUSTED_ORIGINS",
        f"{LAN_ORIGIN},http://example.com/path",
    )
    with pytest.raises(ValueError) as exc:
        load_settings()
    message = str(exc.value)
    assert "trusted_origins" in message
    assert "第 2 项" in message
    assert "http" in message and "host" in message and "port" in message


def test_create_app_does_not_fall_back_when_origin_config_invalid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_TRUSTED_ORIGINS", "*")
    with pytest.raises(ValueError, match="第 1 项"):
        create_app()


# ---- AC32-103：配置注入与代表性真实写接口 ---------------------------------


def test_create_app_injects_trusted_lan_origin(tmp_path: Path) -> None:
    settings = _settings(tmp_path, LAN_ORIGIN)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/v1/auth/login",
            json={"username": "nobody", "password": "wrong-password"},
            headers={"Origin": LAN_ORIGIN},
        )
        assert response.status_code != 403 or response.json()["error"][
            "code"
        ] != "CSRF_REJECTED", response.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", "/api/v1/auth/login"),
        ("post", "/api/v1/sessions/session-1/turns"),
        ("patch", "/api/v1/datasets/dataset-1/visibility"),
    ],
)
def test_login_analysis_and_patch_share_same_origin_guard(
    tmp_path: Path, method: str, path: str
) -> None:
    with make_test_client(_settings(tmp_path), role="admin") as client:
        response = getattr(client, method)(
            path,
            json={},
            headers={"Origin": "http://evil.example"},
        )
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "CSRF_REJECTED"


def test_health_get_and_originless_existing_client_not_regressed(
    tmp_path: Path,
) -> None:
    with make_test_client(_settings(tmp_path), role=None) as client:
        health = client.get(
            "/healthz", headers={"Origin": "http://evil.example"}
        )
        assert health.status_code == 200
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "nobody", "password": "wrong-password"},
        )
        assert login.status_code == 401
        assert login.json()["error"]["code"] == "AUTH_INVALID_CREDENTIALS"
