from pathlib import Path

import pytest
from pydantic import ValidationError

from datapilot.config import Settings, load_settings

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_defaults_match_confirmed_limits(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path)

    assert settings.host == "127.0.0.1"
    assert settings.port == 8000
    assert settings.max_upload_bytes == 20 * 1024 * 1024
    assert settings.max_rows == 100_000
    assert settings.query_timeout_seconds == 15
    assert settings.max_result_rows == 500
    assert settings.preview_rows == 20
    assert settings.max_clarification_rounds == 2
    assert settings.max_questions_per_round == 5
    assert settings.model_provider == "dashscope"
    assert settings.model_id == "qwen3.8-flash"
    # DEC-20261209-59：模型调用超时放宽到 90 秒（慢通道压 60 秒上限的复盘）
    assert settings.model_timeout_seconds == 90


def test_workspace_root_default_is_independent_of_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    settings = Settings()

    assert settings.workspace_root == PROJECT_ROOT


# DP-124（SEC-017，Q-D124-A 选 A）：host 放宽为「回环 ∪ 0.0.0.0 ∪ 合法 IPv4」；
# 0.0.0.0 / 局域网 IPv4 接受、is_bound_to_loopback 属性、lifespan 警告的断言
# 见 tests/unit/test_lan_binding.py。此处仅钉住「非 IP 字符串仍被拒」。
@pytest.mark.parametrize("host", ["example.com", "999.1.1.1", "", "  "])
def test_rejects_non_ip_host(tmp_path: Path, host: str) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, host=host)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("max_upload_bytes", 20 * 1024 * 1024 + 1),
        ("max_rows", 100_001),
        ("query_timeout_seconds", 16),
        ("max_result_rows", 501),
        ("max_clarification_rounds", 3),
        ("max_questions_per_round", 6),
        ("model_timeout_seconds", 91),
    ],
)
def test_rejects_values_above_hard_limits(tmp_path: Path, field: str, value: int) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, **{field: value})


@pytest.mark.parametrize(
    "field",
    [
        "max_upload_bytes",
        "max_rows",
        "query_timeout_seconds",
        "max_result_rows",
        "preview_rows",
        "max_clarification_rounds",
        "max_questions_per_round",
    ],
)
def test_rejects_non_positive_limits(tmp_path: Path, field: str) -> None:
    with pytest.raises(ValidationError):
        Settings(workspace_root=tmp_path, **{field: 0})


def test_accepts_exact_boundaries(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        max_upload_bytes=20 * 1024 * 1024,
        max_rows=100_000,
        query_timeout_seconds=15,
        max_result_rows=500,
        model_timeout_seconds=90,
    )

    assert settings.max_upload_bytes == 20 * 1024 * 1024
    assert settings.max_rows == 100_000
    assert settings.query_timeout_seconds == 15
    assert settings.max_result_rows == 500
    assert settings.model_timeout_seconds == 90


# ---- DP-050：FR-061 配置加载（EX-038/039 拒绝加载 + 提示合法范围） ----------


def test_load_settings_rejects_invalid_value_with_range_hint(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_MAX_UPLOAD_BYTES", "0")

    with pytest.raises(ValueError) as exc:
        load_settings()

    message = str(exc.value)
    assert "max_upload_bytes" in message
    assert "合法范围" in message
    assert "20971520" in message  # 硬上限 20MB 必须出现在提示里


def test_load_settings_rejects_value_over_hard_cap(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_MAX_UPLOAD_BYTES", str(20 * 1024 * 1024 + 1))

    with pytest.raises(ValueError) as exc:
        load_settings()

    assert "合法范围" in str(exc.value)


def test_load_settings_accepts_boundary_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_MAX_UPLOAD_BYTES", str(20 * 1024 * 1024))

    settings = load_settings()

    assert settings.max_upload_bytes == 20 * 1024 * 1024


def test_load_settings_applies_valid_env_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPILOT_WORKSPACE_ROOT", str(tmp_path))
    monkeypatch.setenv("DATAPILOT_MAX_ROWS", "50000")
    monkeypatch.setenv("DATAPILOT_PREVIEW_ROWS", "5")

    settings = load_settings()

    assert settings.max_rows == 50_000
    assert settings.preview_rows == 5
